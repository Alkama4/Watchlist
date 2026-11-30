from datetime import datetime, timezone
from sqlalchemy import select, func, and_, exists, or_, not_, case
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Type
from app.config import DEFAULT_MAX_QUERY_LIMIT
from app.settings.config import DEFAULT_SETTINGS
from app.services.languages import LanguageContext, fill_translated_fields_dynamically, get_iso_639_1_from_locale, get_user_language_context
from app.enums import SortBy, SortDirection, NameMatchMode
from app.models import (
    Title,
    Season,
    Episode,
    TitleFolder,
    TitleTranslation,
    UserSetting,
    TitleUserDetails,
    EpisodeUserDetails,
    TitleGenre,
    VideoAsset
)
from app.schemas import (
    TitleCardOut,
    TitleCardUserDetailsOut,
    TitleHeroOut,
    TitleHeroUserDetailsOut,
    GenreElement,
    TitleListOut,
    TitleMinimalListOut,
    TitleMinimalOut,
    TitleQueryIn,
)


FUZZY_NAME_THRESHOLD = 0.3

def _base_title_query(user_id: int, title_schema, locale_ctx: LanguageContext):
    stmt = (
        select(Title, TitleUserDetails)
        .outerjoin(
            TitleUserDetails,
            and_(
                TitleUserDetails.title_id == Title.title_id,
                TitleUserDetails.user_id == user_id,
            ),
        )
        .options(
            selectinload(Title.translations),
        )
    )

    if title_schema is TitleHeroOut:
        stmt = stmt.options(
            selectinload(Title.age_ratings),
            selectinload(Title.genres).selectinload(TitleGenre.genre),
        )

    return stmt


def _apply_name_search(stmt, q: TitleQueryIn):
    clean_query = (q.query or "").strip()

    if not clean_query:
        return stmt, None

    # EXACT: Complete title name match (case-insensitive)
    if q.name_match_mode == NameMatchMode.exact:
        name_match = exists().where(
            and_(
                TitleTranslation.title_id == Title.title_id,
                func.lower(TitleTranslation.name) == clean_query.lower()
            )
        )

        return stmt.where(name_match), None

    # CONTAINS: Partial title name match
    elif q.name_match_mode == NameMatchMode.contains:
        # Escape SQL LIKE wildcard characters
        escaped_query = (
            clean_query
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )

        name_match = exists().where(
            and_(
                TitleTranslation.title_id == Title.title_id,
                TitleTranslation.name.ilike(
                    f"%{escaped_query}%",
                    escape="\\"
                )
            )
        )

        return stmt.where(name_match), None

    # FUZZY: Approximate title name matching
    elif q.name_match_mode == NameMatchMode.fuzzy:
        name_match_score = (
            select(
                func.max(
                    func.word_similarity(
                        clean_query,
                        TitleTranslation.name
                    )
                )
            )
            .where(
                TitleTranslation.title_id == Title.title_id
            )
            .correlate(Title)
            .scalar_subquery()
        )

        stmt = stmt.add_columns(
            name_match_score.label("name_match_score")
        )

        stmt = stmt.where(
            name_match_score > FUZZY_NAME_THRESHOLD
        )

        return stmt, name_match_score

    return stmt, None


def _apply_filters(stmt, q: TitleQueryIn):

    # Name filtering handled in it's seperate method
    stmt, name_match_score = _apply_name_search(stmt, q)

    if q.title_type:
        stmt = stmt.where(Title.title_type == q.title_type)

    if q.is_favourite is not None:
        stmt = stmt.where(TitleUserDetails.is_favourite == q.is_favourite)

    if q.in_watchlist is not None:
        stmt = stmt.where(TitleUserDetails.in_watchlist == q.in_watchlist)

    if q.in_library is not None:
        stmt = stmt.where(TitleUserDetails.in_library == q.in_library)

    if q.watch_status is not None:
        if q.watch_status == "not_watched":
            # watch_count is 0 AND all episodes either have 0 or no entry
            episode_subq = (
                select(EpisodeUserDetails.episode_id)
                .join(Episode, Episode.episode_id == EpisodeUserDetails.episode_id)
                .join(Season, Season.season_id == Episode.season_id)
                .where(
                    Season.title_id == Title.title_id,
                    EpisodeUserDetails.user_id == TitleUserDetails.user_id,
                    EpisodeUserDetails.watch_count > 0
                )
            )
            stmt = stmt.where(
                TitleUserDetails.watch_count == 0,
                ~exists(episode_subq)
            )

        elif q.watch_status == "partial":
            # watch_count is 0 but at least one episode has > 0
            episode_subq = (
                select(EpisodeUserDetails.episode_id)
                .join(Episode, Episode.episode_id == EpisodeUserDetails.episode_id)
                .join(Season, Season.season_id == Episode.season_id)
                .where(
                    Season.title_id == Title.title_id,
                    Season.season_number > 0,
                    EpisodeUserDetails.user_id == TitleUserDetails.user_id,
                    EpisodeUserDetails.watch_count > 0
                )
            )
            stmt = stmt.where(
                TitleUserDetails.watch_count == 0,
                exists(episode_subq)
            )

        elif q.watch_status == "completed":
            # Subquery: all released episodes of the title
            released_episodes_subq = (
                select(Episode.episode_id)
                .join(Season, Season.season_id == Episode.season_id)
                .where(
                    Season.title_id == Title.title_id,
                    Episode.air_date <= datetime.now(timezone.utc).date()
                )
            ).subquery()

            # Subquery: any released episode not watched (including missing EpisodeUserDetails)
            unwatched_episodes_subq = (
                select(released_episodes_subq.c.episode_id)
                .outerjoin(
                    EpisodeUserDetails,
                    and_(
                        EpisodeUserDetails.episode_id == released_episodes_subq.c.episode_id,
                        EpisodeUserDetails.user_id == TitleUserDetails.user_id
                    )
                )
                .where(
                    or_(
                        EpisodeUserDetails.watch_count == 0,
                        EpisodeUserDetails.watch_count.is_(None)
                    )
                )
            )

            # Completed if either movie watched or no unwatched released episodes exist
            stmt = stmt.where(
                or_(
                    TitleUserDetails.watch_count > 0,
                    ~exists(unwatched_episodes_subq)
                )
            )

    if q.release_year_min:
        stmt = stmt.where(func.extract("year", Title.release_date) >= q.release_year_min)

    if q.release_year_max:
        stmt = stmt.where(func.extract("year", Title.release_date) <= q.release_year_max)

    if q.is_released is not None:
        if q.is_released is True:
            stmt = stmt.where(Title.release_date <= datetime.now(timezone.utc).date())
        elif q.is_released is False:
            stmt = stmt.where(Title.release_date > datetime.now(timezone.utc).date())

    if q.has_jellyfin_link is not None:
        if q.has_jellyfin_link:
            stmt = stmt.where(Title.jellyfin_id.is_not(None))
        else:
            stmt = stmt.where(Title.jellyfin_id.is_(None))

    if q.has_video_assets is not None:
        asset_exists_subq = (
            select(VideoAsset.video_asset_id)
            .outerjoin(TitleFolder, VideoAsset.title_folder_id == TitleFolder.title_folder_id)
            .outerjoin(Episode, VideoAsset.episode_id == Episode.episode_id)
            .where(
                or_(
                    TitleFolder.title_id == Title.title_id,
                    Episode.title_id == Title.title_id
                )
            )
        )

        if q.has_video_assets is True:
            stmt = stmt.where(exists(asset_exists_subq))
        else:
            stmt = stmt.where(~exists(asset_exists_subq))

    if q.genres_include:
        stmt = stmt.where(
            exists().where(
                and_(
                    TitleGenre.title_id == Title.title_id,
                    TitleGenre.genre_id.in_(q.genres_include)
                )
            )
        )

    if q.genres_exclude:
        stmt = stmt.where(
            not_(
                exists().where(
                    and_(
                        TitleGenre.title_id == Title.title_id,
                        TitleGenre.genre_id.in_(q.genres_exclude)
                    )
                )
            )
        )

    if q.min_tmdb_rating:
        stmt = stmt.where(Title.tmdb_vote_average >= q.min_tmdb_rating)

    if q.min_imdb_rating:
        stmt = stmt.where(Title.imdb_vote_average >= q.min_imdb_rating)

    if q.exclude_title_ids:
        stmt = stmt.where(Title.title_id.notin_(q.exclude_title_ids))

    if q.tmdb_collection_ids:
        stmt = stmt.where(Title.tmdb_collection_id.in_(q.tmdb_collection_ids))

    return stmt, name_match_score


async def _get_user_sort_settings(user_id: int, db) -> dict:
    result = await db.execute(
        select(UserSetting)
        .where(
            UserSetting.user_id == user_id,
            UserSetting.key.in_(["sort_by", "sort_direction"])
        )
    )
    rows = result.scalars().all()
    return {row.key: row.value for row in rows}


def _title_name_sort_expression(locale_ctx: LanguageContext):
    preferred_languages = (
        locale_ctx.iso_639_1_list if locale_ctx else []
    )

    language_order = case(
        *[
            (TitleTranslation.iso_639_1 == iso, index)
            for index, iso in enumerate(preferred_languages)
        ],
        else_=len(preferred_languages)
    )

    return (
        select(TitleTranslation.name)
        .where(
            TitleTranslation.title_id == Title.title_id
        )
        .order_by(
            language_order,
            TitleTranslation.name.asc()
        )
        .limit(1)
        .correlate(Title)
        .scalar_subquery()
    )

async def _apply_sorting_with_user_settings(
    stmt,
    q: TitleQueryIn,
    user_id: int,
    db: AsyncSession,
    name_match_score=None,
    locale_ctx: LanguageContext = None
):
    sort_by = q.sort_by
    sort_dir = q.sort_direction
    sort_by_was_explicit = sort_by is not SortBy.default

    # Load user settings only if the caller asked for "default"
    if sort_by is SortBy.default or sort_dir is SortDirection.default:
        user_settings = await _get_user_sort_settings(user_id, db)

        if sort_by is SortBy.default:
            sort_by = SortBy(user_settings.get(
                "sort_by", DEFAULT_SETTINGS.sort_by
            ))

        if sort_dir is SortDirection.default:
            sort_dir = SortDirection(user_settings.get(
                "sort_direction", DEFAULT_SETTINGS.sort_direction
            ))


    if sort_by == SortBy.similarity:
        # --- FETCH REFERENCE TITLE ---
        ref_stmt = select(
            Title.tmdb_vote_average, 
            Title.release_date, 
            Title.original_language
        ).where(
            Title.title_id == q.reference_title_id
        )
        ref_result = await db.execute(ref_stmt)
        ref_data = ref_result.first()

        if not ref_data:
            raise ValueError(f"Reference title_id {q.reference_title_id} not found.")

        ref_rating, ref_date, ref_lang = ref_data
        ref_rating = float(ref_rating or 0.0)
        ref_year = ref_date.year if ref_date else None

        ref_genres_stmt = select(TitleGenre.genre_id).where(
            TitleGenre.title_id == q.reference_title_id
        )
        ref_genres_result = await db.execute(ref_genres_stmt)
        ref_genres = [row[0] for row in ref_genres_result.all()]

        # --- SCORE CALCULATIONS ---
        # Genre Match Score (Base: 0.0 to 1.0)
        if ref_genres:
            genre_match_subq = (
                select(func.count(TitleGenre.genre_id))
                .where(
                    TitleGenre.title_id == Title.title_id,
                    TitleGenre.genre_id.in_(ref_genres)
                )
                .scalar_subquery()
            )
            title_genre_count_subq = (
                select(func.count(TitleGenre.genre_id))
                .where(TitleGenre.title_id == Title.title_id)
                .scalar_subquery()
            )
            
            avg_genre_count = (len(ref_genres) + title_genre_count_subq) / 2.0
            genre_score = (genre_match_subq * 1.0) / avg_genre_count
        else:
            genre_score = 0.0

        # Rating Proximity Score (Base: 0.0 to 1.0)
        rating_diff = func.abs(func.coalesce(Title.tmdb_vote_average, 0.0) - ref_rating)
        rating_score = (10.0 - rating_diff) / 10.0

        # Era / Release Date Score (Base: 0.0 to 1.0)
        if ref_year:
            title_year = func.extract('year', Title.release_date)
            year_diff = func.coalesce(func.abs(title_year - ref_year), 50)
            capped_diff = case((year_diff > 50, 50), else_=year_diff)
            era_score = 1.0 - (capped_diff / 50.0)
        else:
            era_score = 0.5

        # Language Match Bonus (Multiplier: 1.0 or 1.1)
        if ref_lang:
            lang_match = case(
                (Title.original_language == ref_lang, 1.1),
                else_=1.0
            )
        else:
            lang_match = 1.0

        # --- COMBINE VALUES ---
        weighted_base = (genre_score * 0.6) + (era_score * 0.3) + (rating_score * 0.1)
        similarity_score = (weighted_base * lang_match).label("similarity_score")
        
        stmt = stmt.add_columns(similarity_score)
        stmt = stmt.order_by(similarity_score.desc().nulls_last())
        return stmt
        
    # Mapping for column sorts
    sort_map = {
        SortBy.tmdb_score: Title.tmdb_vote_average,
        SortBy.imdb_score: Title.imdb_vote_average,
        SortBy.popularity: Title.tmdb_vote_count,
        SortBy.runtime: Title.movie_runtime,
        SortBy.release_date: Title.release_date,
        SortBy.last_viewed_at: TitleUserDetails.last_viewed_at,
        SortBy.added_at: TitleUserDetails.added_at,
        SortBy.random: func.random(),
    }
    if sort_by == SortBy.title_name:
        sort_map[SortBy.title_name] = _title_name_sort_expression(locale_ctx)

    col = sort_map.get(sort_by, Title.tmdb_vote_average)

    sort_order = (
        col.desc().nulls_last()
        if sort_dir is SortDirection.desc
        else col.asc().nulls_last()
    )

    if name_match_score is not None:
        relevance_order = name_match_score.desc().nulls_last()

        if sort_by_was_explicit:
            # User-selected sorting takes priority
            stmt = stmt.order_by(sort_order, relevance_order)
        else:
            # Otherwise, prioritize fuzzy relevance
            stmt = stmt.order_by(relevance_order, sort_order)
    else:
        stmt = stmt.order_by(sort_order)

    return stmt


def _add_subqueries(stmt):
    season_count_subq = (
        select(func.count(Season.season_id))
        .where(Season.title_id == Title.title_id)
        .where(Season.season_number != 0)
        .scalar_subquery()
    )

    episode_count_subq = (
        select(func.count(Episode.episode_id))
        .join(Season, Season.season_id == Episode.season_id)
        .where(Season.title_id == Title.title_id)
        .where(Season.season_number != 0)
        .scalar_subquery()
    )

    return stmt.add_columns(
        season_count_subq.label("show_season_count"),
        episode_count_subq.label("show_episode_count")
    )


def _apply_pagination(stmt, q: TitleQueryIn):
    page = q.page_number or 1
    size = q.page_size if q.page_size is not None else DEFAULT_MAX_QUERY_LIMIT

    if size == 0:   # Treat 0 as a bypass
        return stmt, page, size

    return stmt.limit(size).offset((page - 1) * size), page, size


def _build_title_list_out(
    rows, total, page, size,
    title_schema: Type[TitleCardOut | TitleHeroOut],
    user_title_details_schema: Type[TitleCardUserDetailsOut | TitleHeroUserDetailsOut],
    locale_ctx: LanguageContext
) -> TitleListOut:
    titles = []

    for row in rows:
        title = row["Title"]
        user_details = row["TitleUserDetails"]
        season_count = row["show_season_count"]
        episode_count = row["show_episode_count"]
        sim_score = row.get("similarity_score")

        # Use the custom per title local if exists. Use global preferences as backup.
        custom_locale = user_details.chosen_locale if user_details else None
        if custom_locale:
            custom_iso = get_iso_639_1_from_locale(custom_locale)
            effective_iso_list = [custom_iso] + [iso for iso in locale_ctx.iso_639_1_list if iso != custom_iso]
        else:
            effective_iso_list = locale_ctx.iso_639_1_list

        title_data = {
            f: getattr(title, f)
            for f in title_schema.model_fields
            if hasattr(title, f) and f not in {"genres", "user_details"}
        }

        # Dynamically populate translated fields using title-specific preference
        fill_translated_fields_dynamically(
            title_data, 
            title.translations, 
            effective_iso_list, 
            TitleTranslation
        )

        # Absolute fallback for Name
        if not title_data.get("name"):
            title_data["name"] = title.original_title

        title_data.update({
            "show_season_count": season_count,
            "show_episode_count": episode_count,
            "similarity_score": sim_score,
            "user_details": (
                user_title_details_schema.model_validate(user_details, from_attributes=True) 
                if user_details 
                else user_title_details_schema(in_library=False)
            )
        })
        
        if title_schema is TitleHeroOut:
            title_data["genres"] = [GenreElement.model_validate(tg.genre, from_attributes=True) for tg in title.genres]

            rating_map = {r.iso_3166_1: r for r in title.age_ratings}
            title_data["age_rating"] = next(
                (rating_map[iso] for iso in locale_ctx.iso_3166_1_list if iso in rating_map), 
                None
            )

        titles.append(title_schema.model_validate(title_data))

    return TitleListOut(
        titles=titles,
        page_number=page,
        page_size=size,
        total_items=total,
        total_pages=(1 if size == 0 else (total + size - 1) // size)
    )


async def run_title_search(
    db: AsyncSession,
    user_id: int,
    q: TitleQueryIn,
    title_schema: Type[TitleCardOut | TitleHeroOut] = TitleCardOut,
    user_title_details_schema: Type[TitleCardUserDetailsOut | TitleHeroUserDetailsOut] = TitleCardUserDetailsOut,
    locale_ctx: LanguageContext = None
) -> TitleListOut:
    
    # Allow providing fallback when running multiple searches in a row to avoid unnescary work
    if not locale_ctx:
        locale_ctx = await get_user_language_context(db=db, user_id=user_id)

    base_stmt = _base_title_query(user_id, title_schema, locale_ctx)
    base_stmt, name_match_score = _apply_filters(base_stmt, q)

    count_stmt = select(func.count()).select_from(base_stmt.subquery())
    total = (await db.execute(count_stmt)).scalar_one()

    stmt = await _apply_sorting_with_user_settings(base_stmt, q, user_id, db, name_match_score=name_match_score, locale_ctx=locale_ctx)
    stmt = _add_subqueries(stmt)
    stmt, page, size = _apply_pagination(stmt, q)

    result = await db.execute(stmt)
    rows = result.mappings().unique().all()
    return _build_title_list_out(rows, total, page, size, title_schema, user_title_details_schema, locale_ctx)


async def get_title_search_suggestions(
    db: AsyncSession,
    user_id: int,
    query: str,
) -> TitleMinimalListOut:
    locale_ctx = await get_user_language_context(db=db, user_id=user_id)
    
    clean_query = query.strip()
    word_sim = func.word_similarity(clean_query, TitleTranslation.name)
    
    stmt = (
        select(Title)
        .join(Title.translations)
        .join(
            TitleUserDetails,
            (TitleUserDetails.title_id == Title.title_id) & 
            (TitleUserDetails.user_id == user_id)
        )
        .options(
            selectinload(Title.translations.and_(
                TitleTranslation.iso_639_1.in_(locale_ctx.iso_639_1_list)
            )),
        )
        .where(
            TitleUserDetails.in_library.is_(True),
            word_sim > FUZZY_NAME_THRESHOLD
        )
        .order_by(word_sim.desc())
        .limit(5)
    )

    result = await db.execute(stmt)
    result_titles = result.scalars().all()

    suggestions = []
    for title in result_titles:
        title_data = {
            "title_id": title.title_id,
            "name": None
        }
        
        fill_translated_fields_dynamically(
            title_data, 
            title.translations, 
            locale_ctx.iso_639_1_list, 
            TitleTranslation
        )

        if not title_data.get("name"):
            title_data["name"] = title.name_original

        suggestions.append(TitleMinimalOut(**title_data))

    return TitleMinimalListOut(titles=suggestions)
