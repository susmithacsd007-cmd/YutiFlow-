import { useEffect, useState } from "react";
import "./workflow.css";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { auth } from "./api/auth";
import { validOrderContext } from "./api/orderContext";
import { isLive, isPostgres } from "./api/client";
import PostgresOrders from "./pages/PostgresOrders";
import PostgresOrder from "./pages/PostgresOrder";
import PostgresMember from "./pages/PostgresMember";
import PostgresLayout from "./components/PostgresLayout";
import PostgresHome from "./pages/PostgresHome";
import PostgresInventory from "./pages/PostgresInventory";
import PostgresMembers from "./pages/PostgresMembers";
import PostgresRegister from "./pages/PostgresRegister";
import PostgresAssistant from "./pages/PostgresAssistant";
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

const protectedPaths = new Set(["/", "/orders", "/inventory", "/work", "/yukti-ai", "/earnings", "/setup", "/members", "/materials", "/products", "/notifications", "/settings"]);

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
    (protectedPaths.has(candidate.pathname) || /^\/orders\/(new|(?:(?:YF|DEMO)-)?\d+(?:\/edit)?)$/.test(candidate.pathname))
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
    <Route path="/my-work" element={isPostgres ? <PostgresMember member={coordinator} signOut={signOut}/> : <MemberWork member={coordinator} signOut={signOut} />} />
    <Route path="*" element={<Navigate to="/my-work" replace />} />
  </Routes>;

  return <Routes>
    <Route path="/register" element={coordinator ? <Navigate to="/" replace /> : isPostgres ? <PostgresRegister onSignIn={signIn}/> : isLive ? <Register /> : <Navigate to="/login" replace />} />
    <Route path="/login" element={coordinator ? <Navigate replace to={returnPath} /> : <Login onSignIn={signIn} sessionNotice={sessionNotice} />} />
    <Route element={coordinator
      ? isPostgres ? <PostgresLayout signOut={signOut}/> : <Layout coordinator={coordinator} signOut={signOut} />
      : <Navigate replace to="/login" state={{ from: location.pathname + location.search + location.hash }} />}>
      <Route index element={isPostgres ? <PostgresHome/> : <Home />} />
      <Route path="/settings" element={<Settings />} />
      <Route path="/notifications" element={<Notifications />} />
      <Route path="/setup" element={<Setup />} />
      <Route path="/members" element={isPostgres ? <PostgresMembers/> : <Setup section="members" />} />
      <Route path="/materials" element={<Setup section="materials" />} />
      <Route path="/products" element={<Setup section="products" />} />
      <Route path="/orders" element={isPostgres ? <PostgresOrders/> : <Orders />} />
      <Route path="/orders/new" element={isPostgres ? <PostgresOrders create/> : <NewOrder />} />
      <Route path="/orders/:orderId/edit" element={isPostgres ? <PostgresOrder/> : <NewOrder />} />
      <Route path="/orders/:orderId" element={isPostgres ? <PostgresOrder/> : <OrderDetail />} />
      <Route path="/inventory" element={isPostgres ? <PostgresInventory/> : <Navigate to="/materials" replace/>} />
      <Route path="/work" element={isPostgres ? <Navigate to="/inventory" replace/> : <Work />} />
      <Route path="/yukti-ai" element={isPostgres ? <PostgresAssistant/> : <YuktiAI />} />
      <Route path="/earnings" element={isPostgres ? <PostgresOrders title="Earnings and payouts"/> : <EarningsPage />} />
      <Route path="*" element={<Navigate replace to="/" />} />
    </Route>
  </Routes>;
}








