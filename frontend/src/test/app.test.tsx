import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../app/router";
import { AuthProvider } from "../features/auth/AuthContext";
import { ShipmentDetailPage } from "../features/shipments/ShipmentDetailPage";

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
});
