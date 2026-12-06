import { UserManager, WebStorageStateStore } from "oidc-client-ts";

import type { OidcConfig } from "../api/auth";

/** Authorization code flow with PKCE (oidc-client-ts uses PKCE by default for `code`). */
export function createUserManager(config: OidcConfig): UserManager {
  return new UserManager({
    authority: config.issuer,
    client_id: config.client_id,
    redirect_uri: `${window.location.origin}/auth/callback`,
    post_logout_redirect_uri: `${window.location.origin}/sign-in`,
    response_type: "code",
    scope: config.scopes || "openid profile email",
    extraQueryParams: config.audience ? { audience: config.audience } : undefined,
    userStore: new WebStorageStateStore({ store: window.sessionStorage }),
  });
}

export async function startOidcSignIn(config: OidcConfig, returnTo: string): Promise<void> {
  await createUserManager(config).signinRedirect({ state: { returnTo } });
}

export async function completeOidcSignIn(config: OidcConfig): Promise<{ token: string; returnTo: string }> {
  const user = await createUserManager(config).signinRedirectCallback();
  const state = user.state as { returnTo?: string } | undefined;
  return { token: user.access_token, returnTo: state?.returnTo ?? "/" };
}

export async function clearOidcUser(config: OidcConfig): Promise<void> {
  await createUserManager(config).removeUser();
}
