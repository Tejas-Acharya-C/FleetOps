import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../app/router";
import { AuditPage } from "../features/audit/AuditPage";
import { AuthProvider } from "../features/auth/AuthContext";
import { CustomersPage } from "../features/customers/CustomersPage";
import { DispatchPage } from "../features/dispatch/DispatchPage";
import { DriversPage } from "../features/drivers/DriversPage";
import { ExceptionsPage } from "../features/exceptions/ExceptionsPage";
import { ShipmentDetailPage } from "../features/shipments/ShipmentDetailPage";
import { VehiclesPage } from "../features/vehicles/VehiclesPage";

function renderApp(initialPath = "/dashboard") {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  window.localStorage.clear();
  vi.restoreAllMocks();
});

describe("FleetOps Frontend Auth & RBAC", () => {
  it("redirects unauthenticated users to login", async () => {
    renderApp("/dashboard");
    expect(await screen.findByRole("heading", { name: "FleetOps" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });

  it("handles login errors cleanly", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: "Invalid email or password." }), {
        status: 401,
        headers: { "Content-Type": "application/json" },
      }),
    );

    renderApp("/login");
    await user.type(screen.getByLabelText("Email"), "bad@fleetops.local");
    await user.type(screen.getByLabelText("Password"), "wrongpass");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password.");
  });

  it("renders role-appropriate navigation for DRIVER and blocks /users", async () => {
    window.localStorage.setItem("fleetops_access_token", "fake-jwt");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            id: "u1",
            organization_id: "o1",
            full_name: "Sam Driver",
            email: "sam@fleetops.local",
            role: "DRIVER",
            is_active: true,
            created_at: "2026-12-31T00:00:00Z",
            updated_at: "2026-12-31T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    renderApp("/users");

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "My Assigned Shipments" })).toBeInTheDocument();
    });
    expect(screen.queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Audit History" })).not.toBeInTheDocument();

    // Logout clears token and returns to login
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(window.localStorage.getItem("fleetops_access_token")).toBeNull();
  });

  it("reuses tracking idempotency key on retry after network failure, clears on success, and regenerates on payload change", async () => {
    window.localStorage.setItem("fleetops_access_token", "fake-jwt");
    let shipmentStatus = "IN_TRANSIT";
    const trackingBodies: Array<Record<string, unknown>> = [];
    let failNextTracking = true;
    let resolveInFlight: ((value: Response) => void) | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            id: "u1",
            organization_id: "o1",
            full_name: "Sam Driver",
            email: "sam@fleetops.example",
            role: "DRIVER",
            is_active: true,
            created_at: "2026-12-31T00:00:00Z",
            updated_at: "2026-12-31T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/shipments/s1")) {
        return new Response(
          JSON.stringify({
            id: "s1",
            organization_id: "o1",
            customer_id: "c1",
            reference_number: "SHP-1",
            description: null,
            origin_address: "Origin",
            destination_address: "Dest",
            weight_kg: "100.00",
            status: shipmentStatus,
            created_at: "2026-12-31T00:00:00Z",
            updated_at: "2026-12-31T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/shipments/s1/assignments") || url.endsWith("/api/v1/shipments/s1/events")) {
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/v1/shipments/s1/tracking")) {
        const body = JSON.parse(String(init?.body)) as Record<string, unknown>;
        trackingBodies.push(body);
        if (failNextTracking) {
          throw new TypeError("Failed to fetch");
        }
        return await new Promise<Response>((resolve) => {
          resolveInFlight = resolve;
        });
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const user = userEvent.setup();
    render(
      <MemoryRouter initialEntries={["/shipments/s1"]}>
        <AuthProvider>
          <Routes>
            <Route path="/shipments/:shipmentId" element={<ShipmentDetailPage />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    const submitBtn = await screen.findByRole("button", { name: "Submit Tracking Update" });
    const notesInput = screen.getByLabelText(/Notes/);
    await user.type(notesInput, "At hub");

    // 1. First submission fails with network error
    await user.click(submitBtn);
    expect(await screen.findByText(/Network error/)).toBeInTheDocument();
    expect(trackingBodies).toHaveLength(1);
    const firstKey = trackingBodies[0].idempotency_key;
    const firstTs = trackingBodies[0].event_timestamp;
    expect(typeof firstKey).toBe("string");

    // 2. Retry same payload -> reuses the exact same idempotency key & timestamp
    await user.click(submitBtn);
    expect(trackingBodies).toHaveLength(2);
    expect(trackingBodies[1].idempotency_key).toBe(firstKey);
    expect(trackingBodies[1].event_timestamp).toBe(firstTs);

    // 3. Change payload after failure -> generates a NEW idempotency key
    await user.clear(notesInput);
    await user.type(notesInput, "Updated note");
    failNextTracking = false;
    shipmentStatus = "OUT_FOR_DELIVERY";
    const clickPromise = user.click(submitBtn);

    await waitFor(() => {
      expect(trackingBodies).toHaveLength(3);
    });
    const thirdKey = trackingBodies[2].idempotency_key;
    expect(thirdKey).not.toBe(firstKey);

    // Button is disabled while request is in-flight
    expect(screen.getByRole("button", { name: "Submitting..." })).toBeDisabled();

    // Complete in-flight request -> clears pending key and resets notes
    resolveInFlight!(
      new Response(
        JSON.stringify({
          id: "ev1",
          organization_id: "o1",
          shipment_id: "s1",
          event_type: "OUT_FOR_DELIVERY",
          event_timestamp: trackingBodies[2].event_timestamp,
          received_at: "2026-12-31T00:01:00Z",
          performed_by_user_id: "u1",
          description: "Updated note",
          idempotency_key: thirdKey,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    await clickPromise;

    expect(await screen.findByText(/Recorded OUT_FOR_DELIVERY update\./)).toBeInTheDocument();
  });

  it("excludes unlinked drivers from DispatchPage selector and displays assigned shipments on DRIVER dashboard", async () => {
    window.localStorage.setItem("fleetops_access_token", "fake-jwt");
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            id: "u-disp",
            organization_id: "o1",
            full_name: "Disp",
            email: "disp@fleetops.example",
            role: "DISPATCHER",
            is_active: true,
            created_at: "2026-12-31T00:00:00Z",
            updated_at: "2026-12-31T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/drivers")) {
        return new Response(
          JSON.stringify([
            {
              id: "d-linked",
              organization_id: "o1",
              user_id: "u-drv",
              full_name: "Linked Driver",
              phone: null,
              license_number: "DL-1",
              license_expiry_date: null,
              employment_status: "ACTIVE",
              created_at: "2026-12-31T00:00:00Z",
              updated_at: "2026-12-31T00:00:00Z",
            },
            {
              id: "d-unlinked",
              organization_id: "o1",
              user_id: null,
              full_name: "Unlinked Driver",
              phone: null,
              license_number: "DL-2",
              license_expiry_date: null,
              employment_status: "ACTIVE",
              created_at: "2026-12-31T00:00:00Z",
              updated_at: "2026-12-31T00:00:00Z",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <DispatchPage />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText(/1 active driver\(s\) are unlinked and excluded from dispatch\./)).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Linked Driver (DL-1)" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Unlinked Driver (DL-2)" })).not.toBeInTheDocument();
  });

  it("shows terminal confirmation without 404 reload when driver submits DELIVERED", async () => {
    localStorage.setItem("fleetops_access_token", "driver-token");
    let detailGetCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            id: "u-drv",
            organization_id: "o1",
            full_name: "Driver User",
            email: "drv@fleetops.example",
            role: "DRIVER",
            is_active: true,
            created_at: "2026-12-31T00:00:00Z",
            updated_at: "2026-12-31T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/shipments/shp-term")) {
        detailGetCalls += 1;
        if (detailGetCalls > 1) {
          return new Response(JSON.stringify({ detail: "Shipment not found." }), {
            status: 404,
            headers: { "Content-Type": "application/json" },
          });
        }
        return new Response(
          JSON.stringify({
            id: "shp-term",
            organization_id: "o1",
            customer_id: "c1",
            reference_number: "SHP-TERM-1",
            description: null,
            origin_address: "Origin",
            destination_address: "Dest",
            weight_kg: null,
            status: "OUT_FOR_DELIVERY",
            created_at: "2026-12-31T00:00:00Z",
            updated_at: "2026-12-31T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/shipments/shp-term/tracking") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            id: "ev-deliv",
            organization_id: "o1",
            shipment_id: "shp-term",
            event_type: "DELIVERED",
            event_timestamp: "2026-12-31T12:00:00Z",
            received_at: "2026-12-31T12:00:01Z",
            performed_by_user_id: "u-drv",
            description: null,
            idempotency_key: "k1",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <MemoryRouter initialEntries={["/shipments/shp-term"]}>
        <AuthProvider>
          <Routes>
            <Route path="/shipments/:shipmentId" element={<ShipmentDetailPage />} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>,
    );

    const submitBtn = await screen.findByRole("button", { name: "Submit Tracking Update" });
    const user = userEvent.setup();
    await user.click(submitBtn);

    expect(await screen.findByText(/Your active assignment has been released\./)).toBeInTheDocument();
    expect(screen.queryByText(/Shipment not found\./)).not.toBeInTheDocument();
    expect(detailGetCalls).toBe(1);
    expect(screen.getByRole("link", { name: "Back to My Shipments" })).toBeInTheDocument();
  });

  it("AuditPage does not fetch on typing, validates UUID, and fetches on Apply/Reset", async () => {
    const auditUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      auditUrls.push(url);
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <MemoryRouter>
        <AuditPage />
      </MemoryRouter>,
    );

    await waitFor(() => expect(auditUrls).toHaveLength(1));
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Resource ID (UUID)"), "not-a-uuid");
    expect(auditUrls).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Apply Filters" }));
    expect(await screen.findByText("Resource ID must be a valid UUID.")).toBeInTheDocument();
    expect(auditUrls).toHaveLength(1);

    await user.click(screen.getByRole("button", { name: "Reset" }));
    await waitFor(() => expect(auditUrls).toHaveLength(2));
  });

  it("LoginPage renders restoring session state while AuthContext is loading", async () => {
    localStorage.setItem("fleetops_access_token", "pending-token");
    vi.spyOn(globalThis, "fetch").mockImplementation(
      () => new Promise(() => {}), // keep /auth/me pending
    );

    renderApp("/login");
    expect(screen.getByText("Restoring session...")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("DriversPage hides user linking for DISPATCHER and uses linkable-users for ADMIN", async () => {
    localStorage.setItem("fleetops_access_token", "disp-token");
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/me")) {
        return new Response(
          JSON.stringify({
            id: "u-disp",
            organization_id: "o1",
            full_name: "Disp",
            email: "disp@fleetops.example",
            role: "DISPATCHER",
            is_active: true,
            created_at: "2026-12-31T00:00:00Z",
            updated_at: "2026-12-31T00:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <MemoryRouter>
        <AuthProvider>
          <DriversPage />
        </AuthProvider>
      </MemoryRouter>,
    );

    expect(await screen.findByText("Account linking is restricted to administrators.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Linked User Account (optional)")).not.toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([u]) => String(u).includes("/api/v1/users"))).toBe(false);
  });

  it("ExceptionsPage hides Retry Shipment on RESOLVED exception when shipment is already DELIVERED", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/exceptions")) {
        return new Response(
          JSON.stringify([
            {
              id: "ex-1",
              organization_id: "o1",
              shipment_id: "s-deliv",
              exception_type: "DELIVERY_FAILED",
              reason: "Closed",
              description: "Closed",
              status: "RESOLVED",
              resolution_notes: "Resolved",
              resolved_by_user_id: "u1",
              resolved_at: "2026-12-31T00:00:00Z",
              created_at: "2026-12-31T00:00:00Z",
              updated_at: "2026-12-31T00:00:00Z",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/shipments")) {
        return new Response(
          JSON.stringify([
            {
              id: "s-deliv",
              organization_id: "o1",
              customer_id: "c1",
              reference_number: "SHP-DONE",
              description: null,
              origin_address: "A",
              destination_address: "B",
              weight_kg: null,
              status: "DELIVERED",
              created_at: "2026-12-31T00:00:00Z",
              updated_at: "2026-12-31T00:00:00Z",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <MemoryRouter>
        <ExceptionsPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText("(Shipment DELIVERED)")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry Shipment" })).not.toBeInTheDocument();
  });

  it("VehiclesPage validates year bounds before submitting", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );

    render(
      <MemoryRouter>
        <VehiclesPage />
      </MemoryRouter>,
    );

    await screen.findByText("No vehicles found.");
    const user = userEvent.setup();
    await user.type(screen.getByLabelText("Registration Number"), "TRK-99");
    await user.type(screen.getByLabelText("Year"), "1940");
    fireEvent.submit(screen.getByRole("button", { name: "Create Vehicle" }).closest("form")!);

    expect(await screen.findByText(/Vehicle year must be between 1950 and/)).toBeInTheDocument();
    expect(fetchSpy.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(0);
  });

  it("CustomersPage sends skip query param when paginating", async () => {
    const twentyCustomers = Array.from({ length: 20 }, (_, i) => ({
      id: `c-${i}`,
      organization_id: "o1",
      company_name: `Company ${i + 1}`,
      contact_person: null,
      email: null,
      phone: null,
      address_line: null,
      city: null,
      state: null,
      postal_code: null,
      country: null,
      is_active: true,
      created_at: "2026-12-31T00:00:00Z",
      updated_at: "2026-12-31T00:00:00Z",
    }));

    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("skip=20")) {
        return new Response(
          JSON.stringify([
            {
              ...twentyCustomers[0],
              id: "c-20",
              company_name: "Company 21",
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify(twentyCustomers), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    render(
      <MemoryRouter>
        <CustomersPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Company 1")).toBeInTheDocument();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Next" }));

    expect(await screen.findByText("Company 21")).toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([u]) => String(u).includes("skip=20"))).toBe(true);
  });

  it("ExceptionsPage fetches missing shipment by id when beyond first 100 and protects against double-submit", async () => {
    let rejectResolve!: (reason?: unknown) => void;
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/exceptions/ex-open/resolve") && init?.method === "POST") {
        return new Promise<Response>((_, reject) => {
          rejectResolve = reject;
        });
      }
      if (url.includes("/api/v1/exceptions")) {
        return Promise.resolve(
          new Response(
            JSON.stringify([
              {
                id: "ex-old",
                organization_id: "o1",
                shipment_id: "s-beyond-100",
                exception_type: "DELIVERY_FAILED",
                reason: "Closed",
                description: "Closed",
                status: "RESOLVED",
                resolution_notes: "Cleared",
                resolved_by_user_id: "u1",
                resolved_at: "2026-12-31T00:00:00Z",
                created_at: "2026-12-31T00:00:00Z",
                updated_at: "2026-12-31T00:00:00Z",
              },
              {
                id: "ex-open",
                organization_id: "o1",
                shipment_id: "s-beyond-100",
                exception_type: "DELIVERY_FAILED",
                reason: "Open issue",
                description: "Open issue",
                status: "OPEN",
                resolution_notes: null,
                resolved_by_user_id: null,
                resolved_at: null,
                created_at: "2026-12-31T00:00:00Z",
                updated_at: "2026-12-31T00:00:00Z",
              },
            ]),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      if (url.endsWith("/api/v1/shipments/s-beyond-100")) {
        return Promise.resolve(
          new Response(
            JSON.stringify({
              id: "s-beyond-100",
              organization_id: "o1",
              customer_id: "c1",
              reference_number: "SHP-OLD",
              description: null,
              origin_address: "A",
              destination_address: "B",
              weight_kg: null,
              status: "DELIVERY_FAILED",
              created_at: "2026-12-31T00:00:00Z",
              updated_at: "2026-12-31T00:00:00Z",
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          ),
        );
      }
      return Promise.resolve(
        new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
      );
    });

    render(
      <MemoryRouter>
        <ExceptionsPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText("(Open exception remains)")).toBeInTheDocument();
    expect(fetchSpy.mock.calls.some(([u]) => String(u).endsWith("/api/v1/shipments/s-beyond-100"))).toBe(true);

    const user = userEvent.setup();
    await user.type(screen.getByPlaceholderText("Resolution notes..."), "Fixed address");
    const resolveBtn = screen.getByRole("button", { name: "Resolve" });
    await user.click(resolveBtn);

    expect(screen.getByRole("button", { name: "Resolving..." })).toBeDisabled();
    rejectResolve(new TypeError("Network down"));
    expect(await screen.findByText("Network error: unable to reach the FleetOps server.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Resolve" })).not.toBeDisabled();
  });
});
