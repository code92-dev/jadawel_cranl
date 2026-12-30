<template>
  <div class="iframe-element">
    <p
      v-if="
        (element.source_type === IFRAME_SOURCE_TYPES.URL && !resolvedURL) ||
        (element.source_type === IFRAME_SOURCE_TYPES.EMBED && !resolvedEmbed)
      "
      class="iframe-element__empty"
      :style="{ height: `${element.height}px` }"
    >
      {{
        element.url || element.embed
          ? mode === 'editing'
            ? $t('iframeElementForm.emptyValue')
            : ''
          : $t('iframeElementForm.missingValue')
      }}
    </p>
    <template v-else>
      <client-only
        ><iframe
          :key="`sandbox-${sandbox}`"
          class="iframe-element__iframe"
          :height="element.height"
          :src="
            element.source_type === IFRAME_SOURCE_TYPES.URL ? resolvedURL : null
          "
          :srcdoc="
            element.source_type === IFRAME_SOURCE_TYPES.EMBED
              ? resolvedEmbed
              : null
          "
          :sandbox="sandbox"
          :style="isEditMode ? 'pointer-events: none' : ''"
        >
        </iframe>
        <template #placeholder>
          <div
            :style="{ height: `${element.height}px` }"
            class="loading-spinner iframe-element__placeholder"
          />
        </template>
      </client-only>
    </template>
  </div>
</template>

<script>
import element from '@jadawel/modules/builder/mixins/element'
import { IFRAME_SOURCE_TYPES } from '@jadawel/modules/builder/enums'
import { ensureString } from '@jadawel/modules/core/utils/validator'
import { isWebFrontendHostname } from '@jadawel/modules/core/utils/publishedSite'
import {
  EDITOR_EMBED_SANDBOX,
  RESTRICTED_SANDBOX,
  getUrlSandbox,
  parseIframeUrl,
} from '@jadawel/modules/builder/utils/iframe'

export default {
  name: 'IFrameElement',
  mixins: [element],
  props: {
    /**
     * @type {Object}
     * @property {string} source_type - If the iframe is an external URL or embed
     * @property {string} url - A link to the page to embed (optional)
     * @property {string} embed - Inline HTML to be embedded (optional)
     * @property {string} height - Height in pixels of the iframe (optional)
     */
    element: {
      type: Object,
      required: true,
    },
  },
  computed: {
    parsedURL() {
      return parseIframeUrl(
        ensureString(this.resolveFormula(this.element.url)),
        typeof window === 'undefined'
          ? this.$config.public.publicWebFrontendUrl
          : window.location.href
      )
    },
    resolvedURL() {
      return this.parsedURL?.href ?? ''
    },
    resolvedEmbed() {
      return ensureString(this.resolveFormula(this.element.embed))
    },
    /**
     * Whether scripts on this page can reach the session of a Jadawel user. Only an
     * application published on a hostname of its own is known not to be.
     */
    isPageRestricted() {
      return (
        this.mode !== 'public' ||
        this.applicationContext.mode !== 'public' ||
        this.$isWebFrontendHostname !== false ||
        typeof window === 'undefined' ||
        isWebFrontendHostname(window.location.hostname, this.$config.public)
      )
    },
    /**
     * Also the key of the iframe. A browser reads `sandbox` when the iframe
     * navigates, so an iframe that stays while its content and permissions change
     * would load the new content with the old permissions.
     */
    sandbox() {
      if (
        this.element.source_type === IFRAME_SOURCE_TYPES.URL &&
        this.parsedURL
      ) {
        return getUrlSandbox(this.parsedURL, {
          isPageRestricted: this.isPageRestricted,
          pageHostname: window.location.hostname,
          publicConfig: this.$config.public,
        })
      }
      if (this.isEditMode) {
        return EDITOR_EMBED_SANDBOX
      }
      return this.isPageRestricted ? RESTRICTED_SANDBOX : null
    },
    IFRAME_SOURCE_TYPES() {
      return IFRAME_SOURCE_TYPES
    },
  },
}
</script>
