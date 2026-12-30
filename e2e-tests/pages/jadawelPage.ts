import { Locator, Page, expect } from "@playwright/test";
import { jadawelConfig } from "../playwright.config";
import { User } from "../fixtures/user";

import { GotoOptions } from "@nuxt/test-utils/e2e";

type GotoFn = (url: string, options?: GotoOptions) => Promise<Response | null>;

export type PageConfig = { page: Page; goto: GotoFn };

export class JadawelPage {
  readonly page: Page;
  readonly _goto: any;
  readonly baseUrl = jadawelConfig.PUBLIC_WEB_FRONTEND_URL;
  pageUrl: string;

  constructor({ page, goto }: PageConfig) {
    this.page = page;
    this._goto = goto;
  }

  async authenticate(user: User) {
    await this.setSessionCookie(user);
    await this.page.goto(this.baseUrl);
  }

  // The app restores a previous session from this cookie.
  protected async setSessionCookie(user: User) {
    await this.page.context().addCookies([
      { name: "jwt_token", value: user.refreshToken, url: this.baseUrl },
    ]);
  }

  async goto(params = {}) {
    await this._goto(this.getFullUrl(), {
      waitUntil: "hydration",
      ...params,
    });
  }

  async checkOnPage() {
    await expect(this.page.url()).toBe(this.getFullUrl());
  }

  async changeDropdown(
    currentValue: string,
    newValue: string,
    location?: Locator,
  ) {
    await (location ? location : this.page)
      .locator(".dropdown__selected-text")
      .getByText(currentValue)
      .click();
    await (location ? location : this.page)
      .locator(".select__item")
      .getByText(newValue)
      .click();
  }

  getFullUrl() {
    return `${this.baseUrl}/${this.pageUrl}`;
  }
}
