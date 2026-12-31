import { apiRequest } from "./client";
import type {
  Assignment,
  Shipment,
  ShipmentEvent,
  ShipmentStatus,
  TrackingEventType,
} from "../types/api";

export interface ShipmentCreatePayload {
  customer_id: string;
  reference_number: string;
  description?: string | null;
  origin_address: string;
  destination_address: string;
  weight_kg?: string | number | null;
}

export interface ShipmentUpdatePayload {
  description?: string | null;
  origin_address?: string;
  destination_address?: string;
  weight_kg?: string | number | null;
}

export function listShipments(params?: {
  skip?: number;
  limit?: number;
  status?: ShipmentStatus;
  customer_id?: string;
  reference_number?: string;
}): Promise<Shipment[]> {
  return apiRequest<Shipment[]>("/api/v1/shipments", { query: params });
}

export function getShipment(shipmentId: string): Promise<Shipment> {
  return apiRequest<Shipment>(`/api/v1/shipments/${shipmentId}`);
}

export function createShipment(payload: ShipmentCreatePayload): Promise<Shipment> {
  return apiRequest<Shipment>("/api/v1/shipments", { method: "POST", body: payload });
}

export function updateShipment(shipmentId: string, payload: ShipmentUpdatePayload): Promise<Shipment> {
  return apiRequest<Shipment>(`/api/v1/shipments/${shipmentId}`, { method: "PATCH", body: payload });
}

export function markReadyForDispatch(shipmentId: string): Promise<Shipment> {
  return apiRequest<Shipment>(`/api/v1/shipments/${shipmentId}/ready-for-dispatch`, { method: "POST" });
}

export function assignShipment(
  shipmentId: string,
  driver_id: string,
  vehicle_id: string,
): Promise<Assignment> {
  return apiRequest<Assignment>(`/api/v1/shipments/${shipmentId}/assign`, {
    method: "POST",
    body: { driver_id, vehicle_id },
  });
}

export function releaseShipment(shipmentId: string, reason?: string): Promise<Shipment> {
  return apiRequest<Shipment>(`/api/v1/shipments/${shipmentId}/release`, {
    method: "POST",
    body: reason ? { reason } : undefined,
  });
}

export function cancelShipment(shipmentId: string, reason?: string): Promise<Shipment> {
  return apiRequest<Shipment>(`/api/v1/shipments/${shipmentId}/cancel`, {
    method: "POST",
    body: reason ? { reason } : undefined,
  });
}

export function retryShipment(shipmentId: string): Promise<Shipment> {
  return apiRequest<Shipment>(`/api/v1/shipments/${shipmentId}/retry`, { method: "POST" });
}

export function listShipmentAssignments(shipmentId: string): Promise<Assignment[]> {
  return apiRequest<Assignment[]>(`/api/v1/shipments/${shipmentId}/assignments`);
}

export function listShipmentEvents(shipmentId: string): Promise<ShipmentEvent[]> {
  return apiRequest<ShipmentEvent[]>(`/api/v1/shipments/${shipmentId}/events`);
}

export function submitTracking(
  shipmentId: string,
  payload: {
    event_type: TrackingEventType;
    event_timestamp: string;
    description?: string | null;
    idempotency_key: string;
  },
): Promise<ShipmentEvent> {
  return apiRequest<ShipmentEvent>(`/api/v1/shipments/${shipmentId}/tracking`, {
    method: "POST",
    body: payload,
  });
}
