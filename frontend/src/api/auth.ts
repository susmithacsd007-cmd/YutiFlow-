import { demoCoordinator, demoCredentials } from "../mocks/demo";
import type { AuthClient, Coordinator } from "../types/auth";
import { ApiError, isLive, liveSession, request } from "./client";

const sessionKey = "yuktiflow.demo.session";

const mockAuth: AuthClient = {
  async restore() {
    return sessionStorage.getItem(sessionKey) === "active" ? demoCoordinator : null;
  },
  async signIn({ email, password }) {
    const address = email.trim().toLowerCase();
    const sampleLogin = address === demoCredentials.email && password === demoCredentials.password;
    const existingLogin = address === "coordinator@demo.invalid" && password === "yukti-demo";
    if (!sampleLogin && !existingLogin) {
      throw new Error("Use the sample email and password shown below.");
    }
    sessionStorage.setItem(sessionKey, "active");
    return demoCoordinator;
  },
  async signOut() {
    sessionStorage.removeItem(sessionKey);
  },
};

const liveAuth: AuthClient = {
  async restore() {
    if (!liveSession.get()) return null;
    try {
      return await request<Coordinator>("/auth/me");
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return null;
      throw error;
    }
  },
  async signIn(credentials) {
    const { coordinator, token } = await request<{ coordinator: Coordinator; token: string }>("/auth/login", credentials);
    liveSession.set(token);
    return coordinator;
  },
  async signOut() {
    try {
      if (liveSession.get()) await request("/auth/logout", {});
    } finally {
      liveSession.clear();
    }
  },
};

export const auth = isLive ? liveAuth : mockAuth;
