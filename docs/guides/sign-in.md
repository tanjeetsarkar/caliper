# Set up sign-in

Caliper has two sign-in modes:

| Mode | When | How people sign in |
| --- | --- | --- |
| **Demo** | `ENV=local` and no `OIDC_ISSUER` | Choose a demo person. Never use this with real data. |
| **Single sign-on** | `OIDC_ISSUER` set (required outside `ENV=local`) | Your identity provider: Okta, Microsoft Entra ID, Keycloak, Auth0, Google Workspace via a broker, … |

Any provider that supports **OpenID Connect** with **authorization code + PKCE** and
issues **JWT access tokens** works.

## 1. Register Caliper with your provider

Create a *single-page application* / *public client*:

| Setting | Value |
| --- | --- |
| Redirect (callback) URL | `https://caliper.example.com/auth/callback` |
| Post-logout redirect URL | `https://caliper.example.com/sign-in` |
| Grant type | Authorization code with PKCE (no client secret) |
| Scopes | `openid profile email` (plus whatever your provider needs for roles) |
| Access token audience | e.g. `caliper` (must be a JWT, not an opaque token) |

## 2. Configure Caliper

```bash
PUBLIC_URL=https://caliper.example.com
OIDC_ISSUER=https://login.example.com/realms/acme   # must serve /.well-known/openid-configuration
OIDC_CLIENT_ID=caliper
OIDC_AUDIENCE=caliper
```

Caliper checks every token's signature (via the provider's published keys), issuer,
audience and expiry. `OIDC_ISSUER` and `OIDC_AUDIENCE` are both required outside
`ENV=local`, so tokens your provider issues for other applications are refused.

## 3. Map roles

Caliper's roles are `viewer`, `analyst`, `steward` and `admin` (see
[concepts](../concepts.md#roles)). Create groups or app roles in your provider and send
them in a token claim:

```bash
OIDC_ROLES_CLAIM=roles          # claim holding a list of role names (dots for nesting: realm_access.roles)
OIDC_ROLE_PREFIX=caliper-       # so "caliper-analyst" means analyst; other roles are ignored
OIDC_DEFAULT_ROLE=viewer        # for people with none of the roles
```

If someone has several roles, the most powerful one is used. All of their roles,
including ones without the prefix, are also available to row-level rules
(`applies_to_roles` in the metric YAML), so a provider role such as `regional_manager`
can limit which rows a person sees.

## 4. Map the organization (tenant)

```bash
OIDC_TENANT_CLAIM=tenant_id     # claim with the person's organization
OIDC_DEFAULT_TENANT=default     # used when the claim is missing (single-company setups)
OIDC_NAME_CLAIM=name            # display name, used for "who approved this"
OIDC_ORG_UNITS_CLAIM=rls_attributes.allowed_org_units   # optional list for row-level rules
```

## 5. Allow some people to see masked columns (optional)

Columns listed under `masked_columns` show as `***` for everyone. To let specific people
see them, add a claim named `scopes` to their access token: a list that includes
`pii:unmask` (most providers can add a custom claim from a group membership).

## 6. Check it

Open Caliper, sign in, and look at **Admin** → **Setup checklist** → *Sign-in*. The user
menu shows your name and role. If sign-in fails, see
[troubleshooting](../troubleshooting.md#sign-in).

## Provider notes

**Keycloak**: create an *OpenID Connect* client with *Client authentication* off and
*Standard flow* on. Add an *Audience* mapper that puts `caliper` in the access token.
`OIDC_ISSUER=https://keycloak.example.com/realms/<realm>`. Realm roles are in
`OIDC_ROLES_CLAIM=realm_access.roles`, client roles in
`resource_access.<client-id>.roles`. Add a *User Attribute* mapper for `tenant_id` if you
have several organizations.

**Okta**: create an *OIDC – Single-Page Application*. Use an authorization server
(e.g. `OIDC_ISSUER=https://<org>.okta.com/oauth2/default`) and set `OIDC_AUDIENCE` to its
audience (`api://default` unless you changed it). Add a `roles` (or `groups`) claim to
the access token, filtered to your Caliper groups.

**Microsoft Entra ID**: register an app with a *Single-page application* redirect URI.
Under *Expose an API*, set an Application ID URI and add a scope, e.g. `access`; under *App
roles* create `caliper-analyst` and so on, and assign them. Then:

```bash
OIDC_ISSUER=https://login.microsoftonline.com/<directory-id>/v2.0
OIDC_CLIENT_ID=<application-id>
OIDC_AUDIENCE=<application-id>
OIDC_SCOPES=openid profile email api://<application-id>/access
OIDC_ROLE_PREFIX=caliper-
OIDC_TENANT_CLAIM=tid
```

In the app manifest set `"accessTokenAcceptedVersion": 2`, so tokens use the v2 issuer
above and the application id as audience. Requesting the API scope makes Entra issue an
access token meant for Caliper.

**Google Workspace** and other providers that issue *opaque* access tokens can't be used
directly. Put a broker such as Keycloak, Dex or Auth0 in front.

## API and AI tools

Scripts and AI assistants use the same tokens: send `Authorization: Bearer <access
token>` (see the [API reference](../reference/api.md)).
