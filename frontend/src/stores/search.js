import { defineStore } from 'pinia';
import { ref, computed, watch } from 'vue';
import { fastApi } from '@/utils/fastApi';
import { useRouter } from 'vue-router';

const router = useRouter();

const PARAM_MAP = {
    title_type:       ['type',      'string'],
    watch_status:     ['status',    'string'],
    is_favourite:     ['fav',       'boolean'],
    in_watchlist:     ['watchlist', 'boolean'],
    has_jellyfin_link:['jellyfin',  'boolean'],
    has_video_assets: ['video',     'boolean'],
    genres_include:   ['genres_inc','array'],
    genres_exclude:   ['genres_exc','array'],
    sort_by:          ['sort',      'string'],
    sort_direction:   ['dir',       'string'],
    name_match_mode:  ['match',     'string'],
};

const absoluteInitialSearchParams = {
    title_type: null,
    watch_status: null,
    is_favourite: null,
    in_watchlist: null,
    has_jellyfin_link: null,
    has_video_assets: null,
    genres_include: [],
    genres_exclude: [],
    sort_by: 'default',
    sort_direction: 'default',
    name_match_mode: 'contains',
};

const initialSearchResults = {
    titles: [],
    page_number: 1,
    page_size: 0,
    total_items: 0,
    total_pages: 1
};

export const SMART_COLLECTIONS = {
    favourites: {
        header: 'Favourites',
        params: {
            is_favourite: true
        }
    },
    watchlist: {
        header: 'Watchlist',
        params: {
            in_watchlist: true
        }
    },
    jellyfin: {
        header: 'Jellyfin',
        params: {
            has_jellyfin_link: true
        }
    },
    video_assets: {
        header: 'Video Assets',
        params: {
            has_video_assets: true
        }
    }
};

export const useSearchStore = defineStore('search', () => {
    // --- State ---
    const query = ref('');
    const tmdbFallback = ref(false);
    const headerLabel = ref('');
    const pageNumber = ref(1);
    const waitingFor = ref({ firstPage: false, additionalPage: false });
    
    const currentRouteName = ref('');

    // Dynamic initial params based on current route
    const activeInitialParams = ref({ ...absoluteInitialSearchParams });
    
    const searchParams = ref({ ...absoluteInitialSearchParams });
    const searchResults = ref({ ...initialSearchResults });
    const genres = ref([]);

    // --- URL Sync Utilities ---
    function hydrateFromRoute(route) {
        currentRouteName.value = route.name;
        const isSmart = route.name === 'Smart Collection';
        const collectionId = route.params.smart_collection_id;
        
        let baseParams = {
            ...absoluteInitialSearchParams,
            ...(route.name === 'Search' && {
                sort_by: 'name_match',
            }),
            ...(route.name !== 'Search' && {
                name_match_mode: 'contains',
            }),
        };
        
        // Determine context baseline
        if (isSmart && SMART_COLLECTIONS[collectionId]) {
            const config = SMART_COLLECTIONS[collectionId];
            headerLabel.value = config.header;
            document.title = `${config.header} - Watchlist`
            baseParams = { ...baseParams, ...config.params };
        } else if (route.name === 'Library') {
            headerLabel.value = 'Library';
        } else {
            headerLabel.value = '';
        }

        activeInitialParams.value = baseParams;

        const routeQuery = route.query;
        const newParams = { ...baseParams };
        
        query.value = routeQuery.q || '';
        tmdbFallback.value = routeQuery.tmdb === 'true';

        // Only parse filters if we are NOT on the barebones 'Search' route
        if (route.name !== 'Search') {
            Object.entries(PARAM_MAP).forEach(([internalKey, [urlKey, type]]) => {
                const rawValue = routeQuery[urlKey];
                if (rawValue === undefined || rawValue === null) return;

                if (type === 'boolean') {
                    newParams[internalKey] = rawValue === 'true' ? true : rawValue === 'false' ? false : null;
                } 
                else if (type === 'array') {
                    const val = Array.isArray(rawValue) ? rawValue[0] : rawValue;
                    newParams[internalKey] = val.split(',').map(Number).filter(n => !isNaN(n));
                } 
                else {
                    newParams[internalKey] = rawValue;
                }
            });
        }

        searchParams.value = newParams;
    }

    const queryForUrl = computed(() => {
        const params = {};

        if (query.value) params.q = query.value;
        if (tmdbFallback.value) params.tmdb = 'true';

        // Omit filter params entirely if on the barebones 'Search' route
        if (currentRouteName.value !== 'Search') {
            Object.entries(PARAM_MAP).forEach(([internalKey, [urlKey, type]]) => {
                const value = searchParams.value[internalKey];
                const baseValue = activeInitialParams.value[internalKey];
                
                if (type === 'array') {
                    const baseArray = Array.isArray(baseValue) ? baseValue : [];
                    if (Array.isArray(value) && value.length > 0) {
                        if (value.length !== baseArray.length || !value.every((v, i) => v === baseArray[i])) {
                            params[urlKey] = value.join(',');
                        }
                    }
                } 
                else if (value !== null && value !== undefined && value !== baseValue) {
                    params[urlKey] = String(value);
                }
            });
        }

        return params;
    });

    // --- Helpers ---
    const isDirty = (key) => {
        const current = searchParams.value[key];
        const initial = activeInitialParams.value[key];

        if (Array.isArray(current) && Array.isArray(initial)) {
            return current.length !== initial.length || 
                !current.every((val, index) => val === initial[index]);
        }
        return current !== initial;
    };

    const searchParamsIsDirty = computed(() => {
        return Object.keys(absoluteInitialSearchParams).some(key => isDirty(key));
    });

    // --- Actions ---
    function resetResults() {
        pageNumber.value = 1;
        searchResults.value = { ...initialSearchResults };
    }

    function resetFilters() {
        searchParams.value = JSON.parse(JSON.stringify(activeInitialParams.value)); 
    }

    function cycleSort() {
        const mapping = {
            'default': 'asc',
            'asc': 'desc',
            'desc': 'default'
        };
        searchParams.value.sort_direction = mapping[searchParams.value.sort_direction] || 'default';
    }

    async function fetchGenres() {
        if (genres.value.length > 0) return;
        try {
            const response = await fastApi.titles.genres();
            genres.value = response.genres.map(({ tmdb_genre_id, genre_name }) => ({
                label: genre_name,
                value: tmdb_genre_id,
            }));
        } catch (error) {
            console.error("Failed to fetch genres:", error);
        }
    }

    async function runSearch(append = false) {
        if (append && (waitingFor.value.additionalPage || searchResults.value.page_number >= searchResults.value.total_pages)) {
            return;
        }

        try {
            if (!append) {
                waitingFor.value.firstPage = true;
                pageNumber.value = 1;
                resetResults();
            } else {
                waitingFor.value.additionalPage = true;
                pageNumber.value += 1;
            }

            const params = {
                query: query.value,
                page_number: pageNumber.value,

                ...(tmdbFallback.value
                    ? {}
                    : currentRouteName.value === 'Search'
                        ? { sort_by: searchParams.value.sort_by }
                        : searchParams.value
                )
            };

            const response = await (tmdbFallback.value 
                ? fastApi.titles.searchTmdb(params) 
                : fastApi.titles.search(params));

            response.titles.forEach((item, i) => item.batchIndex = i);

            if (append) {
                searchResults.value = {
                    ...response,
                    titles: [...searchResults.value.titles, ...response.titles]
                };
            } else {
                searchResults.value = response;
            }
        } catch (error) {
            console.error("Search failed", error);
        } finally {
            waitingFor.value.additionalPage = false;
            waitingFor.value.firstPage = false;
        }
    }

    function submit() {
        if (query.value || !tmdbFallback.value) {
            runSearch();
        }
    }

    return {
        query,
        tmdbFallback,
        headerLabel,
        searchParams,
        activeInitialParams,
        absoluteInitialSearchParams,
        pageNumber,
        waitingFor,
        searchResults,
        genres,
        hydrateFromRoute,
        queryForUrl,
        isDirty,
        searchParamsIsDirty,
        resetResults,
        resetFilters,
        cycleSort,
        fetchGenres,
        runSearch,
        submit
    };
});
