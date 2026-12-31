import { useCallback, useEffect, useState, type FormEvent } from "react";
import { listAuditLogs } from "../../api/audit";
import { ApiError } from "../../api/client";
import type { AuditLog } from "../../types/api";

const PAGE_SIZE = 25;

export function AuditPage() {
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [action, setAction] = useState("");
  const [resourceType, setResourceType] = useState("");
  const [resourceId, setResourceId] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setLogs(
        await listAuditLogs({
          skip,
          limit: PAGE_SIZE,
          action: action.trim() || undefined,
          resource_type: resourceType.trim() || undefined,
          resource_id: resourceId.trim() || undefined,
          start_date: startDate ? new Date(startDate).toISOString() : undefined,
          end_date: endDate ? new Date(endDate).toISOString() : undefined,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load audit logs.");
    } finally {
      setLoading(false);
    }
  }, [action, endDate, resourceId, resourceType, skip, startDate]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  function handleFilterSubmit(e: FormEvent) {
    e.preventDefault();
    setSkip(0);
    void loadData();
  }

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Audit History</h1>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <div className="card">
        <form onSubmit={handleFilterSubmit} className="form-grid">
          <div className="field">
            <label htmlFor="au-action">Action</label>
            <input
              id="au-action"
              placeholder="e.g. SHIPMENT_ASSIGNED"
              value={action}
              onChange={(e) => setAction(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-rtype">Resource Type</label>
            <input
              id="au-rtype"
              placeholder="e.g. SHIPMENT"
              value={resourceType}
              onChange={(e) => setResourceType(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-rid">Resource ID (UUID)</label>
            <input
              id="au-rid"
              value={resourceId}
              onChange={(e) => setResourceId(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-start">Start Date</label>
            <input
              id="au-start"
              type="datetime-local"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-end">End Date</label>
            <input
              id="au-end"
              type="datetime-local"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
            />
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button type="submit" className="btn btn-primary">
              Apply Filters
            </button>
          </div>
        </form>
      </div>

      <div className="card">
        {loading ? (
          <p className="muted">Loading audit history...</p>
        ) : logs.length === 0 ? (
          <p className="muted">No audit logs matched your filters.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Occurred At</th>
                  <th>Action</th>
                  <th>Resource</th>
                  <th>Actor User ID</th>
                  <th>Metadata</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((log) => (
                  <tr key={log.id}>
                    <td>{new Date(log.occurred_at).toLocaleString()}</td>
                    <td className="mono">{log.action}</td>
                    <td className="mono">
                      {log.resource_type} ({log.resource_id.slice(0, 8)}...)
                    </td>
                    <td className="mono">{log.actor_user_id.slice(0, 8)}...</td>
                    <td className="mono">
                      {log.metadata ? JSON.stringify(log.metadata) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <div className="actions-row" style={{ marginTop: 12, justifyContent: "flex-end" }}>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={skip === 0}
            onClick={() => setSkip((v) => Math.max(0, v - PAGE_SIZE))}
          >
            Previous
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            disabled={logs.length < PAGE_SIZE}
            onClick={() => setSkip((v) => v + PAGE_SIZE)}
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
}
