import { apiRequest } from "./client";
import type { Driver, DriverEmploymentStatus } from "../types/api";

export interface DriverPayload {
  full_name: string;
  phone?: string | null;
  license_number: string;
  license_expiry_date?: string | null;
  user_id?: string | null;
  employment_status?: DriverEmploymentStatus;
}

export interface LinkableDriverUser {
  id: string;
  full_name: string;
  email: string;
  is_active: boolean;
}

export function listLinkableDriverUsers(driverId?: string): Promise<LinkableDriverUser[]> {
  return apiRequest<LinkableDriverUser[]>("/api/v1/drivers/linkable-users", {
    query: driverId ? { driver_id: driverId } : undefined,
  });
}

export function listDrivers(params?: {
  skip?: number;
  limit?: number;
  employment_status?: DriverEmploymentStatus;
}): Promise<Driver[]> {
  return apiRequest<Driver[]>("/api/v1/drivers", { query: params });
}

export function createDriver(payload: DriverPayload): Promise<Driver> {
  return apiRequest<Driver>("/api/v1/drivers", { method: "POST", body: payload });
}

export function updateDriver(driverId: string, payload: Partial<DriverPayload>): Promise<Driver> {
  return apiRequest<Driver>(`/api/v1/drivers/${driverId}`, { method: "PATCH", body: payload });
}

export function deactivateDriver(driverId: string): Promise<Driver> {
  return apiRequest<Driver>(`/api/v1/drivers/${driverId}`, { method: "DELETE" });
}
