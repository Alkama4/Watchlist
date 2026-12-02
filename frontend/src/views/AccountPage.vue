<script setup>
import { onMounted, ref } from 'vue'
import { fastApi, fetchData } from '@/utils/fastApi';
import { useAuthStore } from '@/stores/auth';
import { useSettingsStore } from '@/stores/settings';
import ModalConfimation from '@/components/modal/ModalConfimation.vue';
import ModalBase from '@/components/modal/ModalBase.vue';
import NoticeBlock from '@/components/NoticeBlock.vue';
import FormMessage from '@/components/FormMessage.vue';
import LoadingButton from '@/components/LoadingButton.vue';
import ThemePicker from '@/components/ThemePicker.vue';
import { CheckCircle, User, XCircle } from '@boxicons/vue';

// Stores
const auth = useAuthStore();
const settingsStore = useSettingsStore();

// Local State
const username = ref('')
const user_id = ref('')

const deletePassword = ref('')
const deletePasswordElement = ref(null)
const deleteError = ref('')
const formMessageElement = ref(null)
const jellyfinConfig = ref({})
const videoAssetsConfig = ref({})

const waitingFor = ref({});

// Modals
const ModalLogOutConfirm = ref(null)
const ModalDeleteFirst = ref(null)
const ModalDeleteSecond = ref(null)

async function checkMe() {
    try {
        const response = await fastApi.auth.me.get()
        const user = response.data || response
        username.value = user.username
        user_id.value = user.user_id
    } catch (err) {
        console.error('Failed to fetch user details', err)
    }
}

async function logOut() {
    if (!await ModalLogOutConfirm.value.query()) return;
    await auth.logout();
}

function inputType(value_type) {
    if (value_type === 'int') return 'number';
    return 'text';
}

async function handleUpdate(key, event) {
    if (event && event.target) {
        if (!event.target.checkValidity()) return;
    }
    const value = event.target.value;
    await settingsStore.updateSetting(key, value);
}

function toggleCustomTheme() {
    const current = settingsStore.preferences.theme;
    const nextTheme = (current === 'true-black') ? 'midnight' : 'true-black';
    settingsStore.updateSetting('theme', nextTheme);
}

async function deleteAccountInit() {
    if (!await ModalDeleteFirst.value.query()) return;
    ModalDeleteSecond.value.open();
    setTimeout(() => {
        deletePasswordElement.value.focus();
    }, 1)
}

async function deleteAccountFinalize() {
    try {
        await fastApi.auth.me.delete({ password: deletePassword.value })
        ModalDeleteSecond.value.close();
        await auth.logout(true);
    } catch(e) {
        const status = e.response?.status
        const detail = e.response?.data?.detail
        deleteError.value = status === 400 ? "Invalid password" : (detail || e.message);
        formMessageElement.value.show()
    }
}

async function syncJellyfin() {
    waitingFor.value.jellyfinSync = true;
    try {
        const response = await fastApi.integrations.syncJellyfin();
        alert(`${response.message} ${response.details.newly_linked_or_updated} links added/updated, ${response.details.removed_links} removed, ${response.details.total_titles_processed} processed, ${response.details.jellyfin_library_size} titles in Jellyfin`)
    } catch(e) {
        alert(JSON.parse(e.request.response).detail);
    } finally {
        waitingFor.value.jellyfinSync = false;
    }
}

async function fetchJellyfinConfig() {
    waitingFor.value.jellyfinConfig = true;
    try {
        const response = await fetchData({
            method: 'get',
            url: `/config/jellyfin?connection_check=true`
        })
        jellyfinConfig.value = response;
    } finally {
        waitingFor.value.jellyfinConfig = false;
    }
}

async function fetchVideoAssetsConfig() {
    waitingFor.value.videoAssetsConfig = true;
    try {
        const response = await fetchData({
            method: 'get',
            url: `/config/video_assets`
        })
        videoAssetsConfig.value = response;
    } finally {
        waitingFor.value.videoAssetsConfig = false;
    }
}

onMounted(async () => {
    // Parallelize for speed
    await Promise.all([
        checkMe(),
        settingsStore.syncSettings(),
        fetchJellyfinConfig(),
        fetchVideoAssetsConfig(),
    ]);
})
</script>

<template>
    <div class="account-page layout-contained layout-spacing-top layout-spacing-bottom">
        <div class="profile-column">
            <section class="card profile-card">
                <div class="avatar"><User pack="filled" size="lg"/></div>
                <h2 class="name">{{ username }}</h2>
                <p>User ID: {{ user_id }}</p>

                <div class="button-column">
                    <button @click="logOut" class="btn-primary">Log out</button>
                    <button>Change Password</button>
                    <hr>
                    <button @click="deleteAccountInit" class="btn-negative">Delete Account</button>
                </div>
            </section>
            <section class="integrations">
                <h2>Integrations</h2>
                <h4>Jellyfin</h4>
                <div class="integration-grid">
                    <span class="row-label">
                        Configured
                    </span>
                    <div class="row-value" :class="{'loading-wave': waitingFor.jellyfinConfig}">
                        <CheckCircle v-if="jellyfinConfig?.is_configured" pack="filled" style="color: var(--c-positive);"/>
                        <XCircle v-else pack="filled" style="color: var(--c-negative);"/>
                    </div>

                    <span class="row-label">Base URL</span>
                    <component
                        :is="jellyfinConfig?.base_url ? 'a' : 'div'"
                        :href="jellyfinConfig?.base_url || undefined"
                        :target="jellyfinConfig?.base_url ? '_blank' : undefined"
                        :rel="jellyfinConfig?.base_url ? 'noopener noreferrer' : undefined"
                        class="row-value"
                        :class="{ 'loading-wave value-placeholder': waitingFor.jellyfinConfig }"
                    >
                        {{ jellyfinConfig?.base_url || '-' }}
                    </component>

                    <span class="row-label">
                        API key provided
                    </span>
                    <div class="row-value" :class="{'loading-wave': waitingFor.jellyfinConfig}">
                        <CheckCircle v-if="jellyfinConfig?.api_key_exists" pack="filled" style="color: var(--c-positive);"/>
                        <XCircle v-else pack="filled" style="color: var(--c-negative);"/>
                    </div>

                    <span class="row-label">Server ID (Optional)</span>
                    <div
                        class="row-value"
                        :class="{'loading-wave value-placeholder': waitingFor.jellyfinConfig}"
                    >
                        {{ jellyfinConfig?.server_id || '-'}}
                    </div>

                    <span class="row-label">
                        Server found
                    </span>
                    <div class="row-value" :class="{'loading-wave': waitingFor.jellyfinConfig}">
                        <CheckCircle v-if="jellyfinConfig?.server_reachable" pack="filled" style="color: var(--c-positive);"/>
                        <XCircle v-else pack="filled" style="color: var(--c-negative);"/>
                    </div>

                    <span class="row-label">
                        Authentication success
                    </span>
                    <div class="row-value" :class="{'loading-wave': waitingFor.jellyfinConfig}">
                        <CheckCircle v-if="jellyfinConfig?.auth_success" pack="filled" style="color: var(--c-positive);"/>
                        <XCircle v-else pack="filled" style="color: var(--c-negative);"/>
                    </div>
                </div>
                <div class="integration-action">
                    <LoadingButton
                        id="jellyfin-sync"
                        :loading="waitingFor?.jellyfinSync"
                        :disabled="!jellyfinConfig?.auth_success"
                        @click="syncJellyfin"
                    >
                        Manually synchronize
                    </LoadingButton>
                    <div class="sync-date">Last synced -</div>
                    <!-- <div class="sync-date">Last synced {{ timeFormatters.timestampToFullDate("01-01-2000") }}</div> -->
                </div>
                
                <h4>Video assets</h4>
                <div class="integration-grid">
                    <span class="row-label">
                        Configured
                    </span>
                    <div class="row-value" :class="{'loading-wave': waitingFor.videoAssetsConfig}">
                        <CheckCircle v-if="videoAssetsConfig?.is_configured" pack="filled" style="color: var(--c-positive);"/>
                        <XCircle v-else pack="filled" style="color: var(--c-negative);"/>
                    </div>
                </div>
                <div class="integration-action">
                    <RouterLink
                        to="/video_assets"
                        class="btn no-deco"
                    >
                        Manage Video Assets
                    </RouterLink>
                </div>
            </section>
        </div>

        <div class="settings-column settings-list">
            <h2>Settings</h2>
            
            <h4>General settings</h4>
            <template v-for="setting in settingsStore.schema.filter(s => s.key !== 'theme')" :key="setting.key">
                <label>{{ setting.label }}</label>

                <select
                    v-if="setting.enum_choices"
                    :value="settingsStore.preferences[setting.key]"
                    @change="e => settingsStore.updateSetting(setting.key, e.target.value)"
                >
                    <option
                        v-for="choice in setting.enum_choices"
                        :key="choice.value"
                        :value="choice.value"
                    >
                        {{ choice.label }}
                    </option>
                </select>

                <input
                    v-else
                    :value="settingsStore.preferences[setting.key]"
                    :type="inputType(setting.value_type)"
                    :placeholder="setting.default_value"
                    @blur="e => handleUpdate(setting.key, e)"
                />
            </template>

            <h4>Themes</h4>
            <ThemePicker/>
        </div>


        <ModalConfimation
            ref="ModalLogOutConfirm"
            header="Log out"
            message="Are you sure you want to log out?"
            confirmLabel="Log out"
        />

        <ModalConfimation
            ref="ModalDeleteFirst"
            header="Delete Account"
            message="Are you sure you want to delete your account? You'll need to confirm with your password."
            confirmLabel="Continue"
            :negativeAction="true"
        />
        <ModalBase ref="ModalDeleteSecond" header="Delete Account">
            <NoticeBlock
                type="negative"
                header="Permanent action"
                message="Deleting your account will permanently remove all associated data. This action cannot be undone."
            />

            <form @submit.prevent="deleteAccountFinalize">
                <FormMessage
                    ref="formMessageElement"
                    :msg="deleteError"
                    :dismissable="true"
                />

                <label for="deletePassword">Account password</label>
                <input 
                    ref="deletePasswordElement"
                    id="deletePassword"
                    type="password"
                    placeholder="Confirm your password"
                    v-model="deletePassword"
                />
    
                <div class="button-row">
                    <button @click.prevent="ModalDeleteSecond.close()">
                        Cancel
                    </button>
                    <button type="submit" :disabled="!deletePassword" class="btn-negative">
                        Delete Account Permanently
                    </button>
                </div>
            </form>
        </ModalBase>
    </div>
</template>

<style scoped>
.account-page {
    display: flex;
    gap: var(--spacing-lg);
    flex-wrap: wrap;
}

/* Profile / Actions column */
.profile-column {
    flex: 1 1 300px;
}
.profile-card {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--spacing-sm);
}
.profile-card .name {
    margin: 0;
}


/* Settings column */
.settings-column {
    flex: 2 1 400px;

    h4 {
        margin-top: var(--spacing-md);
    }
}

.integrations {
  display: block;
}
.integration-grid {
  display: grid;
  grid-template-columns: 1fr auto;
  grid-auto-rows: minmax(36px, auto);
  align-items: center;
  justify-items: end;
  column-gap: 16px;
}
.row-label {
  justify-self: start;
}
.row-value {
  text-align: right;
}

.integration-action {
    display: flex;
    flex-direction: column;
    margin-top: var(--spacing-sm);
    gap: var(--spacing-sm);
}
.sync-date {
    color: var(--c-text-subtle);
    font-size: var(--fs-neg-2);
}

.notice {
    margin-bottom: var(--spacing-md);
    max-width: 500px;
    box-sizing: border-box;
}

hr {
    margin: var(--spacing-sm) var(--spacing-md);
}

</style>
