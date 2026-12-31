import { apiRequest } from "./client";
import type { TokenResponse, User } from "../types/api";

export function login(email: string, password: string): Promise<TokenResponse> {
  return apiRequest<TokenResponse>("/api/v1/auth/login", {
    method: "POST",
    body: { email, password },
    skipAuth: true,
  });
}

export function getMe(): Promise<User> {
  return apiRequest<User>("/api/v1/auth/me");
}
