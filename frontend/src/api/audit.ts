import { apiRequest } from "./client";
import type { AuditLog } from "../types/api";

export function listAuditLogs(params?: {
  skip?: number;
  limit?: number;
  action?: string;
  resource_type?: string;
  resource_id?: string;
  start_date?: string;
  end_date?: string;
}): Promise<AuditLog[]> {
  return apiRequest<AuditLog[]>("/api/v1/audit-logs", { query: params });
}
