import { useCallback, useEffect, useState, type FormEvent } from "react";
import { listAuditLogs } from "../../api/audit";
import { ApiError } from "../../api/client";
import { PaginationControls } from "../../components/ui/PaginationControls";
import type { AuditLog } from "../../types/api";

const PAGE_SIZE = 25;
const UUID_REGEX = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

interface AppliedAuditFilters {
  action: string;
  resourceType: string;
  resourceId: string;
  startDate: string;
  endDate: string;
}

const EMPTY_FILTERS: AppliedAuditFilters = {
  action: "",
  resourceType: "",
  resourceId: "",
  startDate: "",
  endDate: "",
};

export function AuditPage() {
  const [logs, setLogs] = useState<AuditLog[]>([]);
  const [draftAction, setDraftAction] = useState("");
  const [draftResourceType, setDraftResourceType] = useState("");
  const [draftResourceId, setDraftResourceId] = useState("");
  const [draftStartDate, setDraftStartDate] = useState("");
  const [draftEndDate, setDraftEndDate] = useState("");
  const [appliedFilters, setAppliedFilters] = useState<AppliedAuditFilters>(EMPTY_FILTERS);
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
          action: appliedFilters.action || undefined,
          resource_type: appliedFilters.resourceType || undefined,
          resource_id: appliedFilters.resourceId || undefined,
          start_date: appliedFilters.startDate
            ? new Date(appliedFilters.startDate).toISOString()
            : undefined,
          end_date: appliedFilters.endDate
            ? new Date(appliedFilters.endDate).toISOString()
            : undefined,
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load audit logs.");
    } finally {
      setLoading(false);
    }
  }, [appliedFilters, skip]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  function handleFilterSubmit(e: FormEvent) {
    e.preventDefault();
    const trimmedId = draftResourceId.trim();
    if (trimmedId && !UUID_REGEX.test(trimmedId)) {
      setError("Resource ID must be a valid UUID.");
      return;
    }
    setError(null);
    setSkip(0);
    setAppliedFilters({
      action: draftAction.trim(),
      resourceType: draftResourceType.trim(),
      resourceId: trimmedId,
      startDate: draftStartDate,
      endDate: draftEndDate,
    });
  }

  function handleReset() {
    setDraftAction("");
    setDraftResourceType("");
    setDraftResourceId("");
    setDraftStartDate("");
    setDraftEndDate("");
    setError(null);
    setSkip(0);
    setAppliedFilters({ ...EMPTY_FILTERS });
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
              value={draftAction}
              onChange={(e) => setDraftAction(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-rtype">Resource Type</label>
            <input
              id="au-rtype"
              placeholder="e.g. SHIPMENT"
              value={draftResourceType}
              onChange={(e) => setDraftResourceType(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-rid">Resource ID (UUID)</label>
            <input
              id="au-rid"
              value={draftResourceId}
              onChange={(e) => setDraftResourceId(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-start">Start Date</label>
            <input
              id="au-start"
              type="datetime-local"
              value={draftStartDate}
              onChange={(e) => setDraftStartDate(e.target.value)}
            />
          </div>
          <div className="field">
            <label htmlFor="au-end">End Date</label>
            <input
              id="au-end"
              type="datetime-local"
              value={draftEndDate}
              onChange={(e) => setDraftEndDate(e.target.value)}
            />
          </div>
          <div className="actions-row" style={{ alignItems: "flex-end" }}>
            <button type="submit" className="btn btn-primary">
              Apply Filters
            </button>
            <button type="button" className="btn btn-secondary" onClick={handleReset}>
              Reset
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

        <PaginationControls
          skip={skip}
          pageSize={PAGE_SIZE}
          itemCount={logs.length}
          onPageChange={setSkip}
          alignEnd
        />
      </div>
    </div>
  );
}
