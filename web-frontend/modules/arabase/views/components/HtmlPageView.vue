<template>
  <div
    class="html-page-view"
    :class="{ 'html-page-view--app': isApp && !!view.html }"
  >
    <McpArtifactApprovalPanel
      v-if="isWorkspace && !fullScreen"
      :view="view"
      :read-only="readOnly"
      :can-update="canUpdate"
      @approved="$emit('refresh')"
    ></McpArtifactApprovalPanel>
    <PageAppApprovalPanel
      v-if="isApp && !fullScreen"
      :view="view"
      :store-prefix="storePrefix"
      :bar="true"
    ></PageAppApprovalPanel>
    <div v-if="loading" class="html-page-view__state">
      <div class="loading"></div>
    </div>
    <!--
      An empty page means two different things to two different people. To
      whoever can edit the view it is a setup screen: how to get the page
      written, over MCP (and, for administrators, by Sanad). To a visitor
      holding a public link it is just a page that has nothing on it yet, and
      the MCP setup is none of their business — the endpoint list behind it
      needs an account anyway.
    -->
    <HtmlPageOnboarding
      v-else-if="!view.html && !readOnly && canUpdate"
      :database="database"
      :view="view"
    ></HtmlPageOnboarding>
    <div v-else-if="!view.html" class="html-page-view__state">
      <p class="html-page-view__empty-title">
        {{ $t('htmlPageView.emptyTitle') }}
      </p>
      <p class="html-page-view__empty-description">
        {{ $t('htmlPageView.emptyPublicDescription') }}
      </p>
    </div>
    <div v-else-if="stopped" class="html-page-view__state" role="alert">
      <p class="html-page-view__empty-title">
        {{ $t('htmlPageView.stoppedTitle') }}
      </p>
      <p class="html-page-view__empty-description">
        {{ $t('htmlPageView.stoppedDescription') }}
      </p>
      <Button type="secondary" class="margin-top-2" @click="restart">
        {{ $t('htmlPageView.stoppedReload') }}
      </Button>
    </div>
    <!--
      `frameReady` is only true in the browser: the frame must never load before
      this component listens, because the document hands over its port once.
    -->
    <iframe
      v-else-if="frameReady"
      :key="frameKey"
      ref="frame"
      class="html-page-view__frame"
      :class="{ 'html-page-view__frame--hidden': silent }"
      :title="view.name"
      :srcdoc="document"
      sandbox="allow-scripts"
      referrerpolicy="no-referrer"
      @load="onFrameLoad"
    ></iframe>
    <!--
      Over the frame, not instead of it: a page that was only busy goes on where it
      was, with what somebody typed into it.
    -->
    <div v-if="silent" class="html-page-view__cover" role="alert">
      <p class="html-page-view__empty-title">
        {{ $t('htmlPageView.silentTitle') }}
      </p>
      <p class="html-page-view__empty-description">
        {{ $t('htmlPageView.silentDescription') }}
      </p>
      <Button type="secondary" class="margin-top-2" @click="reloadFrame">
        {{ $t('htmlPageView.stoppedReload') }}
      </Button>
    </div>
  </div>
</template>

<script>
import { buildPageDocument } from '@jadawel/modules/arabase/views/utils/pageDocument'
import { createPageBridge } from '@jadawel/modules/arabase/views/utils/pageBridge'
import {
  describePageError,
  runPageCall,
} from '@jadawel/modules/arabase/views/utils/pageCalls'
import {
  isSamePageRoute,
  normaliseParams,
  readPageRoute,
  writePageRoute,
} from '@jadawel/modules/arabase/views/utils/pageRoute'
import PageAppService from '@jadawel/modules/arabase/views/services/pageApp'
import HtmlPageOnboarding from '@jadawel/modules/arabase/views/components/HtmlPageOnboarding'
import McpArtifactApprovalPanel from '@jadawel/modules/arabase/mcp/components/McpArtifactApprovalPanel'
import PageAppApprovalPanel from '@jadawel/modules/arabase/views/components/PageAppApprovalPanel'
import { visibleFieldsInOrder } from '@jadawel/modules/arabase/views/utils/fields'

// A document that keeps leaving its frame is stopped after this many times
// within the period; once or twice may be a page that reloads itself.
const MAX_LEAVES = 3
const LEAVE_PERIOD = 60 * 1000

// How often the document is asked whether it is still there, and how long it may
// stay silent before the frame is covered.
const PING_PERIOD = 1000
const MAX_SILENCE = 4000

// Screen changes a page may make in a period, so it cannot flood the history.
const MAX_SCREEN_CHANGES = 20
const SCREEN_CHANGE_PERIOD = 10 * 1000

/**
 * Renders a page view's HTML.
 *
 * The document is untrusted: it is written by an AI over MCP and by anyone who
 * can edit the view. So it is never rendered on this origin. `sandbox` is set
 * to `allow-scripts` and deliberately *not* `allow-same-origin` — the two
 * together would hand the document our origin back, and with it the viewer's
 * session token. Without `allow-same-origin` the frame gets an opaque origin,
 * and messages are the only way back to this page.
 *
 * Data reaches the page by message rather than by the page calling the API
 * itself, which is also why the backend's CSP can set `connect-src 'none'`.
 * That closes fetch, XHR, WebSocket and beacons, but not every way out: the
 * frame may still navigate itself to a URL carrying the rows, and WebRTC is
 * outside CSP. So the page must only ever be handed rows its author could
 * already read, or that a person approved for this exact document
 * (`arabase/views/app` on the server). Protected MCP values meet that bar only
 * through an approval bound to the exact HTML (`artifact_boundary.py`); do not
 * widen what is sent on the assumption that CSP contains it.
 *
 * A frame that did navigate is still the same `contentWindow`, without our CSP.
 * That is why everything goes through a port the document hands over once: the
 * port dies with the document, and a second document is never given one.
 */
export default {
  name: 'HtmlPageView',
  components: {
    HtmlPageOnboarding,
    McpArtifactApprovalPanel,
    PageAppApprovalPanel,
  },
  props: {
    database: { type: Object, required: true },
    table: { type: Object, required: true },
    view: { type: Object, required: true },
    fields: { type: Array, required: true },
    readOnly: { type: Boolean, required: false, default: false },
    storePrefix: { type: String, required: false, default: '' },
    // Shown on its own address, without Jadawel's menus.
    fullScreen: { type: Boolean, required: false, default: false },
    // Shown in Labib's own window (docs/LABIB_ACCOUNT.md).
    inLabib: { type: Boolean, required: false, default: false },
  },
  emits: ['refresh'],
  data() {
    return {
      mounted: false,
      kitScript: null,
      stopped: false,
      silent: false,
      generation: 0,
    }
  },
  computed: {
    storeKey() {
      return this.storePrefix + 'view/html_page/'
    },
    loading() {
      return (
        this.$store.getters[this.storeKey + 'getLoading'] &&
        !this.$store.getters[this.storeKey + 'getLoaded']
      )
    },
    rows() {
      return this.$store.getters[this.storeKey + 'getRows']
    },
    isPublic() {
      return !!this.$store.getters['page/view/public/getIsPublic']
    },
    /** Whether a person of the workspace is looking, not a public visitor. */
    isWorkspace() {
      return !this.isPublic && !this.readOnly
    },
    canUpdate() {
      return this.$hasPermission(
        'database.table.view.update',
        this.view,
        this.database.workspace.id
      )
    },
    /** Whether the page has settings and there is a person to use them. */
    isApp() {
      return !!this.view.page_app?.enabled && this.isWorkspace
    },
    usesKit() {
      return !!this.view.page_app?.kit
    },
    /** The page's settings; null while they load, false when that failed. */
    app() {
      if (
        !this.isApp ||
        this.$store.getters[this.storeKey + 'getAppViewId'] !== this.view.id
      ) {
        return null
      }
      return this.$store.getters[this.storeKey + 'getApp']
    },
    screens() {
      return this.app?.runtime?.screens || []
    },
    pageRoute() {
      return readPageRoute(this.$route?.query || {}, this.screens)
    },
    frameReady() {
      return this.mounted && (!this.usesKit || this.kitScript !== null)
    },
    frameKey() {
      return `${this.view.id}-${this.generation}`
    },
    document() {
      return buildPageDocument(
        this.view.html,
        this.view.content_security_policy,
        this.usesKit ? this.kitScript || '' : '',
        this.inLabib
      )
    },
    direction() {
      // `<html dir>` is the source of truth for direction in this fork — the
      // arabase plugin sets it from the active locale, and ChartWidget reads it
      // the same way. `$i18n.localeProperties` is undefined in the Options API
      // here, so reading `.dir` off it silently pinned every page to `ltr`,
      // Arabic ones included. `$i18n.locale` is still referenced so this
      // recomputes when the language changes.
      return (
        (this.$i18n.locale && typeof document !== 'undefined'
          ? document.documentElement.dir
          : '') || 'ltr'
      )
    },
    visibleFields() {
      // The backend already withholds hidden fields from the feed; mirroring
      // that here keeps the `fields` array the page reads consistent with the
      // keys that actually appear on its rows.
      const fieldOptions =
        this.view.field_options ||
        this.$store.getters[this.storeKey + 'getAllFieldOptions'] ||
        {}
      return visibleFieldsInOrder(this.fields, fieldOptions).map((field) => ({
        id: field.id,
        name: field.name,
        type: field.type,
        order: fieldOptions[field.id]?.order ?? 0,
      }))
    },
    payload() {
      return {
        fields: this.visibleFields,
        rows: this.rows.map((row) => this.serializeRow(row)),
        view: {
          id: this.view.id,
          name: this.view.name,
          count: this.$store.getters[this.storeKey + 'getCount'],
          rowLimit: this.$store.getters[this.storeKey + 'getRowLimit'],
          truncated: this.$store.getters[this.storeKey + 'getTruncated'],
          locale: this.$i18n.locale,
          dir: this.direction,
        },
      }
    },
    /**
     * Whether the document in this window is not the one the server has now. It
     * may only do again what it could after a reload.
     */
    isStale() {
      return (
        !!this.app &&
        this.app.content_digest !== this.view.page_app?.content_digest
      )
    },
    /** What this person may do through the page; null until that is known. */
    accessKey() {
      return this.app === null || !this.state
        ? null
        : JSON.stringify([
            this.state.app.reason,
            Object.entries(this.state.tables).map(([key, { can }]) => [
              key,
              can,
            ]),
          ])
    },
    /** What the page is told about itself, or null until that is known. */
    state() {
      if (this.isApp && this.app === null) {
        return null
      }
      const runtime = this.app?.runtime
      const usable = !!runtime && !this.isStale
      let reason = this.isPublic ? 'public' : 'off'
      if (this.isStale) {
        reason = 'stale'
      } else if (this.isApp) {
        reason = runtime ? runtime.reason : 'offline'
      }
      return {
        app: {
          id: this.isPublic ? null : this.view.id,
          name: this.view.name,
          locale: this.$i18n.locale,
          dir: this.direction,
          user: runtime?.user || null,
          canSave: usable && runtime.can_save,
          reason,
          reasonText: reason ? this.$t(`pageApp.reasons.${reason}`) : null,
          screens: this.screens,
          fullScreen: this.fullScreen,
        },
        tables: usable ? runtime.tables : {},
      }
    },
  },
  watch: {
    payload() {
      this.send()
    },
    rows() {
      // The feed was loaded again. After a save from this page that was already
      // announced.
      if (this.ownSaves > 0) {
        return
      }
      this.sendChange({ table: null, reason: 'refresh' })
    },
    state() {
      this.sendState()
    },
    accessKey(access, previous) {
      // A page reads its rights when it starts. After an approval or a withdrawal
      // it starts again, rather than keep showing what it could do before.
      if (access !== null && previous !== null) {
        this.reloadFrame()
      }
    },
    pageRoute(route, previous) {
      if (this.state && !isSamePageRoute(route, previous)) {
        this.bridge?.send({ type: 'jadawel:route', payload: route })
      }
    },
    document() {
      this.reloadFrame()
    },
    usesKit: 'loadKit',
    'view.id'() {
      this.disconnect()
      this.restart()
      this.fetchApp()
    },
    'view.page_app.revision'() {
      this.fetchApp()
    },
    // Also without a new revision: an edit can stop an approved page.
    'view.page_app.content_digest'() {
      this.fetchApp()
    },
    isApp() {
      this.fetchApp()
    },
  },
  created() {
    // Not data: a port behind a reactive Proxy does not work, and none of these
    // are ever rendered.
    this.bridge = null
    this.frameLoads = 0
    this.lastPing = 0
    this.lastAnswer = 0
    this.leaves = []
    this.screenChanges = []
    this.ownSaves = 0
  },
  mounted() {
    window.addEventListener('message', this.onMessage)
    window.addEventListener('blur', this.onWindowBlur)
    this.pingTimer = setInterval(this.ping, PING_PERIOD)
    this.mounted = true
    this.loadKit()
    this.fetchApp()
  },
  beforeUnmount() {
    window.removeEventListener('message', this.onMessage)
    window.removeEventListener('blur', this.onWindowBlur)
    clearInterval(this.pingTimer)
    this.disconnect()
  },
  methods: {
    async loadKit() {
      if (!this.usesKit || this.kitScript !== null) {
        return
      }
      try {
        const { getPageKitScript, getPageKitFonts } =
          await import('@jadawel/modules/arabase/views/utils/pageKit')
        const { look } = this.view.page_app
        this.kitScript = (await getPageKitFonts(look)) + getPageKitScript(look)
      } catch {
        // The page still opens; one that needs the kit shows its own error.
        this.kitScript = ''
      }
    },
    async fetchApp() {
      if (!this.isApp) {
        return
      }
      await this.$store.dispatch(this.storeKey + 'fetchApp', {
        viewId: this.view.id,
        contentDigest: this.view.page_app.content_digest,
      })
    },
    /**
     * A click inside the frame stays in the frame's document, so the open
     * header popups (settings, share, the views list) never hear it and stay
     * open over the page. The one sign of it the app gets is its window losing
     * focus to the frame; replay that as a click on the frame element, which
     * is what the popups' click-outside handler listens for.
     */
    onWindowBlur() {
      const frame = this.$refs.frame
      // Checked on the next tick: focus has not moved yet when `blur` fires.
      setTimeout(() => {
        if (frame && document.activeElement === frame) {
          frame.dispatchEvent(new MouseEvent('mousedown', { bubbles: true }))
          frame.dispatchEvent(new MouseEvent('click', { bubbles: true }))
        }
      })
    },
    /**
     * Turn `{ id, order, field_1: … }` into the shape documented in the runtime
     * contract: values keyed by field name, with the raw `field_<id>` keys kept
     * for the case where two fields share a name.
     */
    serializeRow(row) {
      const values = {}
      const raw = {}
      this.visibleFields.forEach((field) => {
        const key = `field_${field.id}`
        raw[key] = row[key] ?? null
        values[field.name] = row[key] ?? null
      })
      return { id: row.id, order: row.order, values, raw }
    },
    /**
     * The one message accepted on the window: a fresh document handing over its
     * port. Everything after that arrives on the port itself.
     */
    onMessage(event) {
      const frame = this.$refs.frame
      // The frame's origin is opaque, so identity is established by comparing
      // the source window, not by checking event.origin.
      if (!frame || event.source !== frame.contentWindow) {
        return
      }
      if (event.data?.type !== 'jadawel:ready' || event.ports?.length !== 1) {
        return
      }
      if (this.bridge) {
        // Only the document we put there may connect. The runtime does so
        // before any author code runs, so a second one is something else.
        return
      }
      this.bridge = createPageBridge({
        port: event.ports[0],
        runCall: this.runCall,
        describeError: (error) => describePageError(error, this.$t),
        onGo: this.goToScreen,
        onHeight: this.applyHeight,
        onAlive: this.onAlive,
        onGone: this.onLeft,
      })
      this.onAlive()
      this.sendState()
      this.send()
    },
    disconnect() {
      this.bridge?.close()
      this.bridge = null
      this.silent = false
    },
    onAlive() {
      this.lastAnswer = Date.now()
      this.silent = false
    },
    /**
     * Ask the document whether it is still there. One that sends its frame away
     * before it finished loading causes no second `load`, and what comes instead
     * need never finish either; but nothing can answer on the port any more.
     */
    ping() {
      const now = Date.now()
      if (now - this.lastPing > 3 * PING_PERIOD) {
        // This window itself was asleep or busy, so silence says nothing.
        this.lastAnswer = now
      }
      this.lastPing = now
      if (this.bridge) {
        this.silent = now - this.lastAnswer > MAX_SILENCE
        this.bridge.send({ type: 'jadawel:ping' })
      }
    },
    /**
     * A frame loads once, with the document we gave it. A second time means that
     * document sent the frame somewhere else, which our policy cannot prevent.
     */
    onFrameLoad() {
      this.frameLoads += 1
      if (this.frameLoads > 1) {
        this.onLeft()
      }
    },
    /** Our document is gone from the frame: put it back, or stop trying. */
    onLeft() {
      const now = Date.now()
      this.leaves = this.leaves.filter((time) => now - time < LEAVE_PERIOD)
      this.leaves.push(now)
      if (this.leaves.length >= MAX_LEAVES) {
        this.disconnect()
        this.stopped = true
      } else {
        this.reloadFrame()
      }
    },
    reloadFrame() {
      this.disconnect()
      this.frameLoads = 0
      // A new element, so the next document can never be mistaken for this one.
      this.generation += 1
    },
    restart() {
      this.leaves = []
      this.stopped = false
      this.reloadFrame()
    },
    applyHeight(height) {
      const frame = this.$refs.frame
      // An app fills the window and scrolls inside its frame.
      if (this.isApp || !frame) {
        return
      }
      if (typeof height !== 'number' || !isFinite(height)) {
        return
      }
      // Bounded: a page that reports a runaway height should not be able to
      // stretch the app's layout indefinitely.
      frame.style.height = `${Math.min(Math.max(height, 120), 20000)}px`
    },
    send() {
      this.bridge?.send({ type: 'jadawel:data', payload: this.payload })
    },
    sendState() {
      if (this.state) {
        this.bridge?.send({
          type: 'jadawel:state',
          payload: { ...this.state, route: this.pageRoute },
        })
      }
    },
    sendChange(change) {
      this.bridge?.send({ type: 'jadawel:change', payload: change })
    },
    async runCall(call) {
      if (!this.isApp) {
        const refused = new Error('This page has no app settings.')
        refused.pageCode = this.isPublic ? 'not_allowed' : 'not_approved'
        throw refused
      }
      const value = await runPageCall(
        PageAppService(this.$client, this.view.page_app.content_digest),
        this.view.id,
        call
      )
      if (['create', 'update'].includes(call.method)) {
        this.afterSave(call.table)
      }
      return value
    },
    /** Tells the page, and loads the feed again: it may show the saved row. */
    async afterSave(table) {
      this.sendChange({ table, reason: 'save' })
      this.ownSaves += 1
      try {
        await this.$store.dispatch(this.storeKey + 'fetch', { view: this.view })
        await this.$nextTick()
      } catch {
        // The row was saved; the feed catches up with the next refresh.
      } finally {
        this.ownSaves -= 1
      }
    },
    /**
     * The page may only change its own screen and params, never the rest of the
     * address.
     */
    async goToScreen(screen, params) {
      if (!this.screens.some((item) => item.key === screen)) {
        return
      }
      const target = { screen, params: normaliseParams(params) }
      if (isSamePageRoute(target, this.pageRoute)) {
        return
      }
      const now = Date.now()
      this.screenChanges = this.screenChanges.filter(
        (time) => now - time < SCREEN_CHANGE_PERIOD
      )
      if (this.screenChanges.length >= MAX_SCREEN_CHANGES) {
        return
      }
      this.screenChanges.push(now)
      await this.$router.push({
        query: writePageRoute(this.$route.query, target),
      })
      // Only the query changed, so no page finishes loading to end the bar.
      this.$nuxt?.callHook('page:loading:end')
    },
  },
}
</script>
