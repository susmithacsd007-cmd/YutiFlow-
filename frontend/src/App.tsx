import { useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { auth } from "./api/auth";
import { validOrderContext } from "./api/orderContext";
import { isLive } from "./api/client";
import Setup from "./pages/Setup";
import Register from "./pages/Register";
import Layout from "./components/Layout";
import Home from "./pages/Home";
import Settings from "./pages/Settings";
import Notifications from "./pages/Notifications";
import Login from "./pages/Login";
import Orders from "./pages/Orders";
import NewOrder from "./pages/NewOrder";
import OrderDetail from "./pages/OrderDetail";
import EarningsPage from "./pages/Earnings";
import YuktiAI from "./pages/YuktiAI";
import Work from "./pages/Work";
import MemberWork from "./pages/MemberWork";
import { State } from "./components/ui";
import type { Coordinator } from "./types/auth";

const protectedPaths = new Set(["/", "/orders", "/work", "/yukti-ai", "/earnings", "/setup", "/members", "/materials", "/products", "/notifications", "/settings"]);

export default function App() {
  const [coordinator, setCoordinator] = useState<Coordinator | null>();
  const [sessionNotice, setSessionNotice] = useState("");
  useEffect(() => {
    let active = true;
    function expired() {
      setSessionNotice("Your session expired. Sign in again.");
      setCoordinator(null);
    }
    window.addEventListener("yukti-session-expired", expired);
    auth.restore().then(
      (session) => { if (active) setCoordinator(session); },
      (error: Error) => { if (active) { setSessionNotice(error.message); setCoordinator(null); } },
    );
    return () => { active = false; window.removeEventListener("yukti-session-expired", expired); };
  }, []);
  const location = useLocation();
  const navigate = useNavigate();
  const requestedPath: unknown = location.state?.from;
  const candidate = typeof requestedPath === "string" && /^\/(?![\/\\])/.test(requestedPath)
    ? new URL(requestedPath, window.location.origin) : undefined;
  if (candidate?.searchParams.has("order") && !validOrderContext(candidate.searchParams.get("order"))) candidate.searchParams.delete("order");
  const returnPath = candidate && candidate.origin === window.location.origin &&
    (protectedPaths.has(candidate.pathname) || /^\/orders\/(new|(?:YF|DEMO)-\d+(?:\/edit)?)$/.test(candidate.pathname))
    ? candidate.pathname + candidate.search + candidate.hash : "/";

  function signIn(session: Coordinator) {
    setSessionNotice("");
    setCoordinator(session);
  }

  async function signOut() {
    await auth.signOut().catch(() => undefined);
    setCoordinator(null);
    navigate("/login", { replace: true });
  }

  if (coordinator === undefined) return <main className="main"><State kind="loading">Checking session…</State></main>;

  if (coordinator?.role === "viewer") return <Routes>
    <Route path="/my-work" element={<MemberWork member={coordinator} signOut={signOut} />} />
    <Route path="*" element={<Navigate to="/my-work" replace />} />
  </Routes>;

  return <Routes>
    <Route path="/register" element={isLive && !coordinator ? <Register /> : <Navigate to="/login" replace />} />
    <Route path="/login" element={coordinator ? <Navigate replace to={returnPath} /> : <Login onSignIn={signIn} sessionNotice={sessionNotice} />} />
    <Route element={coordinator
      ? <Layout coordinator={coordinator} signOut={signOut} />
      : <Navigate replace to="/login" state={{ from: location.pathname + location.search + location.hash }} />}>
      <Route index element={<Home />} />
      <Route path="/settings" element={<Settings />} />
      <Route path="/notifications" element={<Notifications />} />
      <Route path="/setup" element={<Setup />} />
      <Route path="/members" element={<Setup section="members" />} />
      <Route path="/materials" element={<Setup section="materials" />} />
      <Route path="/products" element={<Setup section="products" />} />
      <Route path="/orders" element={<Orders />} />
      <Route path="/orders/new" element={<NewOrder />} />
      <Route path="/orders/:orderId/edit" element={<NewOrder />} />
      <Route path="/orders/:orderId" element={<OrderDetail />} />
      <Route path="/work" element={<Work />} />
      <Route path="/yukti-ai" element={<YuktiAI />} />
      <Route path="/earnings" element={<EarningsPage />} />
      <Route path="*" element={<Navigate replace to="/" />} />
    </Route>
  </Routes>;
}








