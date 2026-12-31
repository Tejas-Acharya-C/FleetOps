import { apiRequest } from "./client";
import type { Customer } from "../types/api";

export interface CustomerPayload {
  company_name: string;
  contact_person?: string | null;
  email?: string | null;
  phone?: string | null;
  address_line?: string | null;
  city?: string | null;
  state?: string | null;
  postal_code?: string | null;
  country?: string | null;
  is_active?: boolean;
}

export function listCustomers(params?: {
  skip?: number;
  limit?: number;
  is_active?: boolean;
}): Promise<Customer[]> {
  return apiRequest<Customer[]>("/api/v1/customers", { query: params });
}

export function createCustomer(payload: CustomerPayload): Promise<Customer> {
  return apiRequest<Customer>("/api/v1/customers", { method: "POST", body: payload });
}

export function updateCustomer(customerId: string, payload: Partial<CustomerPayload>): Promise<Customer> {
  return apiRequest<Customer>(`/api/v1/customers/${customerId}`, { method: "PATCH", body: payload });
}

export function deactivateCustomer(customerId: string): Promise<Customer> {
  return apiRequest<Customer>(`/api/v1/customers/${customerId}`, { method: "DELETE" });
}
