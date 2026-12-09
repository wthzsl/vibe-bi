/**
 * 登录态上下文：token + 用户画像，登录/登出统一在这里维护。
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { api, getToken, type Profile } from "./api";

interface AuthState {
  token: string | null;
  profile: Profile | null;
  loading: boolean;
  login: (employeeId: string, password: string) => Promise<Profile>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTokenState] = useState<string | null>(() => getToken());
  const [profile, setProfile] = useState<Profile | null>(null);
  const [loading, setLoading] = useState(false);

  const refresh = useCallback(async () => {
    if (!getToken()) {
      setProfile(null);
      return;
    }
    setLoading(true);
    try {
      setProfile(await api.me());
    } catch {
      // 登录态失效：清空，路由守卫会跳登录页
      await api.logout();
      setTokenState(null);
      setProfile(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(async (employeeId: string, password: string): Promise<Profile> => {
    const accessToken = await api.login(employeeId, password);
    setTokenState(accessToken);
    const me = await api.me();
    setProfile(me);
    return me;
  }, []);

  const logout = useCallback(async () => {
    await api.logout();
    setTokenState(null);
    setProfile(null);
  }, []);

  const value = useMemo<AuthState>(
    () => ({ token, profile, loading, login, logout, refresh }),
    [token, profile, loading, login, logout, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth 必须在 AuthProvider 内部使用");
  return context;
}
