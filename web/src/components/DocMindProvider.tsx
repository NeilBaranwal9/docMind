"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { switchRole } from "@/lib/api";
import type { RoleName, TokenResponse } from "@/lib/types";

export interface DecodedJWT {
  sub?: string;
  tenant_id?: string;
  role?: string;
  allowed_tags?: string[];
  iss?: string;
  iat?: number;
  exp?: number;
}

interface LastContextSnapshot {
  query: string;
  role: RoleName;
  asOfDate: string;
}

interface DocMindContextValue {
  token: string | null;
  role: RoleName;
  tenantId: string;
  allowedTags: string[];
  expiresAt: string | null;
  decodedJwt: DecodedJWT | null;
  authLoading: boolean;
  authError: string | null;
  asOfDate: string;
  bypassCache: boolean;
  lastSnapshot: LastContextSnapshot | null;
  contextDirty: boolean;
  setAsOfDate: (date: string) => void;
  setBypassCache: (bypass: boolean) => void;
  selectRole: (role: RoleName) => Promise<void>;
  recordExecutedQuery: (query: string, role: RoleName, asOfDate: string) => void;
  registerRerunHandler: (fn: ((query: string) => void) | null) => void;
  triggerRerunLastQuery: () => void;
}

const DocMindContext = createContext<DocMindContextValue | null>(null);

function decodeJwtPayload(token: string): DecodedJWT | null {
  try {
    const parts = token.split(".");
    if (parts.length < 2) return null;
    const base64 = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    const json = atob(padded);
    return JSON.parse(json) as DecodedJWT;
  } catch {
    return null;
  }
}

export function DocMindProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<TokenResponse | null>(null);
  const [role, setRole] = useState<RoleName>("engineering");
  const [asOfDate, setAsOfDate] = useState<string>("2026-04-01");
  const [bypassCache, setBypassCache] = useState<boolean>(false);
  const [authLoading, setAuthLoading] = useState<boolean>(true);
  const [authError, setAuthError] = useState<string | null>(null);
  const [lastSnapshot, setLastSnapshot] = useState<LastContextSnapshot | null>(null);
  const rerunHandlerRef = useRef<((query: string) => void) | null>(null);

  const selectRole = useCallback(async (nextRole: RoleName) => {
    setAuthLoading(true);
    setAuthError(null);
    try {
      const resp = await switchRole(nextRole);
      setSession(resp);
      setRole(resp.role);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Failed to switch role");
    } finally {
      setAuthLoading(false);
    }
  }, []);

  useEffect(() => {
    void selectRole("engineering");
  }, [selectRole]);

  const recordExecutedQuery = useCallback(
    (query: string, executedRole: RoleName, executedDate: string) => {
      setLastSnapshot({ query, role: executedRole, asOfDate: executedDate });
    },
    [],
  );

  const registerRerunHandler = useCallback((fn: ((query: string) => void) | null) => {
    rerunHandlerRef.current = fn;
  }, []);

  const triggerRerunLastQuery = useCallback(() => {
    if (!lastSnapshot || !rerunHandlerRef.current) return;
    rerunHandlerRef.current(lastSnapshot.query);
  }, [lastSnapshot]);

  const decodedJwt = useMemo(
    () => (session?.token ? decodeJwtPayload(session.token) : null),
    [session],
  );

  const contextDirty = Boolean(
    lastSnapshot &&
      (lastSnapshot.role !== role || lastSnapshot.asOfDate !== asOfDate),
  );

  const value: DocMindContextValue = {
    token: session?.token ?? null,
    role,
    tenantId: session?.tenant_id ?? "meridian",
    allowedTags: session?.allowed_tags ?? ["public_employee", "engineering"],
    expiresAt: session?.expires_at ?? null,
    decodedJwt,
    authLoading,
    authError,
    asOfDate,
    bypassCache,
    lastSnapshot,
    contextDirty,
    setAsOfDate,
    setBypassCache,
    selectRole,
    recordExecutedQuery,
    registerRerunHandler,
    triggerRerunLastQuery,
  };

  return <DocMindContext.Provider value={value}>{children}</DocMindContext.Provider>;
}

export function useDocMind(): DocMindContextValue {
  const ctx = useContext(DocMindContext);
  if (!ctx) {
    throw new Error("useDocMind must be used inside DocMindProvider");
  }
  return ctx;
}
