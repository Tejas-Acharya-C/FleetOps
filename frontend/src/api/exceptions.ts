import { apiRequest } from "./client";
import type { ExceptionStatus, ShipmentException } from "../types/api";

export function listExceptions(params?: {
  skip?: number;
  limit?: number;
  status?: ExceptionStatus;
  shipment_id?: string;
}): Promise<ShipmentException[]> {
  return apiRequest<ShipmentException[]>("/api/v1/exceptions", { query: params });
}

export function resolveException(
  exceptionId: string,
  resolution_notes: string,
): Promise<ShipmentException> {
  return apiRequest<ShipmentException>(`/api/v1/exceptions/${exceptionId}/resolve`, {
    method: "POST",
    body: { resolution_notes },
  });
}
