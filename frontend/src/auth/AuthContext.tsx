import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import {
  fetchAuthConfig,
  fetchCapabilities,
  issueLocalToken,
  roleAtLeast,
  type AuthConfig,
  type Capabilities,
  type Role,
} from "../api/auth";
import { getAccessToken, SESSION_EXPIRED_EVENT, setAccessToken } from "../api/client";
import { clearOidcUser } from "./oidc";

interface AuthState {
  config?: AuthConfig;
  configError: unknown;
  retryConfig: () => void;
  user?: Capabilities;
  userError: unknown;
  signedIn: boolean;
  loading: boolean;
  signInWithPersona: (persona: string) => Promise<void>;
  acceptToken: (token: string) => void;
  signOut: () => void;
  can: (minimum: Role) => boolean;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [token, setToken] = useState(getAccessToken);
  const config = useQuery({ queryKey: ["auth-config"], queryFn: ({ signal }) => fetchAuthConfig(signal), staleTime: Infinity });
  const capabilities = useQuery({
    queryKey: ["capabilities", token],
    queryFn: ({ signal }) => fetchCapabilities(signal),
    enabled: Boolean(token),
    staleTime: 5 * 60_000,
    retry: false,
  });

  useEffect(() => {
    const expired = () => setToken(null);
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
  }, []);

  const acceptToken = useCallback((next: string) => {
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== "auth-config" });
    setAccessToken(next);
    setToken(next);
  }, [queryClient]);

  const signInWithPersona = useCallback(async (persona: string) => {
    acceptToken(await issueLocalToken(persona));
  }, [acceptToken]);

  const signOut = useCallback(() => {
    setAccessToken(null);
    setToken(null);
    queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== "auth-config" });
    if (config.data?.oidc) void clearOidcUser(config.data.oidc).catch(() => undefined);
  }, [config.data, queryClient]);

  const value = useMemo<AuthState>(() => ({
    config: config.data,
    configError: config.error,
    retryConfig: () => void config.refetch(),
    user: token ? capabilities.data : undefined,
    userError: capabilities.error,
    signedIn: Boolean(token),
    loading: Boolean(token) && capabilities.isPending,
    signInWithPersona,
    acceptToken,
    signOut,
    can: (minimum: Role) => roleAtLeast(capabilities.data?.role, minimum),
  }), [config, capabilities, token, signInWithPersona, acceptToken, signOut]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
