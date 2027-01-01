import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import {
  createCustomer,
  deactivateCustomer,
  listCustomers,
  updateCustomer,
} from "../../api/customers";
import { PaginationControls } from "../../components/ui/PaginationControls";
import { StatusBadge } from "../../components/ui/StatusBadge";
import type { Customer } from "../../types/api";

const PAGE_SIZE = 20;

export function CustomersPage() {
  const [customers, setCustomers] = useState<Customer[]>([]);
  const [activeFilter, setActiveFilter] = useState<string>("");
  const [skip, setSkip] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  const [editingId, setEditingId] = useState<string | null>(null);
  const [companyName, setCompanyName] = useState("");
  const [contactPerson, setContactPerson] = useState("");
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [addressLine, setAddressLine] = useState("");
  const [city, setCity] = useState("");
  const [stateVal, setStateVal] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [country, setCountry] = useState("");
  const [deactivatingId, setDeactivatingId] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setCustomers(
        await listCustomers({
          skip,
          limit: PAGE_SIZE,
          is_active: activeFilter === "" ? undefined : activeFilter === "true",
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to load customers.");
    } finally {
      setLoading(false);
    }
  }, [activeFilter, skip]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  function resetForm() {
    setEditingId(null);
    setCompanyName("");
    setContactPerson("");
    setEmail("");
    setPhone("");
    setAddressLine("");
    setCity("");
    setStateVal("");
    setPostalCode("");
    setCountry("");
  }

  function startEdit(c: Customer) {
    setEditingId(c.id);
    setCompanyName(c.company_name);
    setContactPerson(c.contact_person ?? "");
    setEmail(c.email ?? "");
    setPhone(c.phone ?? "");
    setAddressLine(c.address_line ?? "");
    setCity(c.city ?? "");
    setStateVal(c.state ?? "");
    setPostalCode(c.postal_code ?? "");
    setCountry(c.country ?? "");
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSuccess(null);
    setSubmitting(true);
    try {
      const payload = {
        company_name: companyName,
        contact_person: contactPerson.trim() || null,
        email: email.trim() || null,
        phone: phone.trim() || null,
        address_line: addressLine.trim() || null,
        city: city.trim() || null,
        state: stateVal.trim() || null,
        postal_code: postalCode.trim() || null,
        country: country.trim() || null,
      };
      if (editingId) {
        await updateCustomer(editingId, payload);
        setSuccess("Customer updated.");
      } else {
        await createCustomer(payload);
        setSuccess("Customer created.");
      }
      resetForm();
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to save customer.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleDeactivate(c: Customer) {
    if (!window.confirm(`Deactivate customer ${c.company_name}?`)) return;
    setError(null);
    setSuccess(null);
    setDeactivatingId(c.id);
    try {
      await deactivateCustomer(c.id);
      setSuccess(`Customer ${c.company_name} deactivated.`);
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.detail : "Failed to deactivate customer.");
    } finally {
      setDeactivatingId(null);
    }
  }

  return (
    <div>
      <div className="page-header">
        <h1 className="page-title">Customers</h1>
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {success && <div className="alert alert-success">{success}</div>}

      <div className="card">
        <h3>{editingId ? "Edit Customer" : "Add Customer"}</h3>
        <form onSubmit={handleSubmit} className="form-grid">
          <div className="field">
            <label htmlFor="c-name">Company Name</label>
            <input id="c-name" value={companyName} onChange={(e) => setCompanyName(e.target.value)} required />
          </div>
          <div className="field">
            <label htmlFor="c-contact">Contact Person</label>
            <input id="c-contact" value={contactPerson} onChange={(e) => setContactPerson(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="c-email">Email</label>
            <input id="c-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="c-phone">Phone</label>
            <input id="c-phone" value={phone} onChange={(e) => setPhone(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="c-address">Address Line</label>
            <input id="c-address" value={addressLine} onChange={(e) => setAddressLine(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="c-city">City</label>
            <input id="c-city" value={city} onChange={(e) => setCity(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="c-state">State</label>
            <input id="c-state" value={stateVal} onChange={(e) => setStateVal(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="c-postal">Postal Code</label>
            <input id="c-postal" value={postalCode} onChange={(e) => setPostalCode(e.target.value)} />
          </div>
          <div className="field">
            <label htmlFor="c-country">Country</label>
            <input id="c-country" value={country} onChange={(e) => setCountry(e.target.value)} />
          </div>
          <div className="actions-row" style={{ alignItems: "flex-end" }}>
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? "Saving..." : editingId ? "Update Customer" : "Create Customer"}
            </button>
            {editingId && (
              <button type="button" className="btn btn-secondary" onClick={resetForm}>
                Cancel
              </button>
            )}
          </div>
        </form>
      </div>

      <div className="card">
        <div className="page-header" style={{ marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Customer Directory ({customers.length})</h3>
          <select
            value={activeFilter}
            onChange={(e) => {
              setSkip(0);
              setActiveFilter(e.target.value);
            }}
          >
            <option value="">All customers</option>
            <option value="true">Active only</option>
            <option value="false">Inactive only</option>
          </select>
        </div>

        {loading ? (
          <p className="muted">Loading customers...</p>
        ) : customers.length === 0 ? (
          <p className="muted">No customers found.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Company</th>
                  <th>Contact</th>
                  <th>Email</th>
                  <th>Phone</th>
                  <th>City</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {customers.map((c) => (
                  <tr key={c.id}>
                    <td>{c.company_name}</td>
                    <td>{c.contact_person ?? "—"}</td>
                    <td>{c.email ?? "—"}</td>
                    <td>{c.phone ?? "—"}</td>
                    <td>{c.city ?? "—"}</td>
                    <td>
                      <StatusBadge status={c.is_active ? "ACTIVE" : "INACTIVE"} />
                    </td>
                    <td>
                      <div className="actions-row">
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => startEdit(c)}>
                          Edit
                        </button>
                        {c.is_active && (
                          <button
                            type="button"
                            className="btn btn-danger btn-sm"
                            disabled={deactivatingId === c.id}
                            onClick={() => void handleDeactivate(c)}
                          >
                            {deactivatingId === c.id ? "Deactivating..." : "Deactivate"}
                          </button>
                        )}
                      </div>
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
          itemCount={customers.length}
          onPageChange={setSkip}
        />
      </div>
    </div>
  );
}
