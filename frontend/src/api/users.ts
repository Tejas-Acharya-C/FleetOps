import { apiRequest } from "./client";
import type { User, UserRole } from "../types/api";

export interface CreateUserPayload {
  full_name: string;
  email: string;
  password: string;
  role: UserRole;
}

export function listUsers(limit = 100, offset = 0): Promise<User[]> {
  return apiRequest<User[]>("/api/v1/users", { query: { limit, offset } });
}

export function createUser(payload: CreateUserPayload): Promise<User> {
  return apiRequest<User>("/api/v1/users", { method: "POST", body: payload });
}

export function deactivateUser(userId: string): Promise<User> {
  return apiRequest<User>(`/api/v1/users/${userId}/deactivate`, { method: "PATCH" });
}
