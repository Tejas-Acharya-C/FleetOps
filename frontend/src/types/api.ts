export type UserRole = "ADMIN" | "DISPATCHER" | "DRIVER";

export type DriverEmploymentStatus =
  | "ACTIVE"
  | "INACTIVE"
  | "ON_LEAVE"
  | "TERMINATED";

export type VehicleOperationalStatus =
  | "ACTIVE"
  | "MAINTENANCE"
  | "OUT_OF_SERVICE";

export type ShipmentStatus =
  | "CREATED"
  | "READY_FOR_DISPATCH"
  | "ASSIGNED"
  | "PICKED_UP"
  | "IN_TRANSIT"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "DELIVERY_FAILED"
  | "CANCELLED";

export type TrackingEventType =
  | "PICKED_UP"
  | "IN_TRANSIT"
  | "OUT_FOR_DELIVERY"
  | "DELIVERED"
  | "DELIVERY_FAILED";

export type ExceptionStatus = "OPEN" | "RESOLVED";

export interface User {
  id: string;
  organization_id: string;
  full_name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface Driver {
  id: string;
  organization_id: string;
  user_id: string | null;
  full_name: string;
  phone: string | null;
  license_number: string;
  license_expiry_date: string | null;
  employment_status: DriverEmploymentStatus;
  created_at: string;
  updated_at: string;
}

export interface Vehicle {
  id: string;
  organization_id: string;
  registration_number: string;
  make: string | null;
  model: string | null;
  year: number | null;
  capacity_kg: string | null;
  operational_status: VehicleOperationalStatus;
  created_at: string;
  updated_at: string;
}

export interface Customer {
  id: string;
  organization_id: string;
  company_name: string;
  contact_person: string | null;
  email: string | null;
  phone: string | null;
  address_line: string | null;
  city: string | null;
  state: string | null;
  postal_code: string | null;
  country: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface Shipment {
  id: string;
  organization_id: string;
  customer_id: string;
  reference_number: string;
  description: string | null;
  origin_address: string;
  destination_address: string;
  weight_kg: string | null;
  status: ShipmentStatus;
  created_at: string;
  updated_at: string;
}

export interface Assignment {
  id: string;
  organization_id: string;
  shipment_id: string;
  driver_id: string;
  vehicle_id: string;
  assigned_at: string;
  released_at: string | null;
  release_reason: string | null;
}

export interface ShipmentEvent {
  id: string;
  organization_id: string;
  shipment_id: string;
  event_type: string;
  event_timestamp: string;
  received_at: string;
  performed_by_user_id: string;
  description: string | null;
  idempotency_key: string | null;
}

export interface ShipmentException {
  id: string;
  organization_id: string;
  shipment_id: string;
  exception_type: string;
  reason: string;
  description: string | null;
  status: ExceptionStatus;
  created_at: string;
  resolved_at: string | null;
  resolved_by_user_id: string | null;
  resolution_notes: string | null;
}

export interface AuditLog {
  id: string;
  organization_id: string;
  actor_user_id: string;
  action: string;
  resource_type: string;
  resource_id: string;
  occurred_at: string;
  metadata: Record<string, unknown> | null;
}
