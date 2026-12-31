import { apiRequest } from "./client";
import type { Vehicle, VehicleOperationalStatus } from "../types/api";

export interface VehiclePayload {
  registration_number: string;
  make?: string | null;
  model?: string | null;
  year?: number | null;
  capacity_kg?: string | number | null;
  operational_status?: VehicleOperationalStatus;
}

export function listVehicles(params?: {
  skip?: number;
  limit?: number;
  operational_status?: VehicleOperationalStatus;
}): Promise<Vehicle[]> {
  return apiRequest<Vehicle[]>("/api/v1/vehicles", { query: params });
}

export function createVehicle(payload: VehiclePayload): Promise<Vehicle> {
  return apiRequest<Vehicle>("/api/v1/vehicles", { method: "POST", body: payload });
}

export function updateVehicle(vehicleId: string, payload: Partial<VehiclePayload>): Promise<Vehicle> {
  return apiRequest<Vehicle>(`/api/v1/vehicles/${vehicleId}`, { method: "PATCH", body: payload });
}

export function deactivateVehicle(vehicleId: string): Promise<Vehicle> {
  return apiRequest<Vehicle>(`/api/v1/vehicles/${vehicleId}`, { method: "DELETE" });
}
