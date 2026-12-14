import { Link, Outlet, useLocation, useNavigate } from "react-router-dom";
import { useAppContext } from "../context/AppContext";

export function MainLayout() {
  const { user, isAuthenticated, logout } = useAppContext() || {};
  const location = useLocation();
  const navigate = useNavigate();

  const isCameraHome = location.pathname === "/";
  const isAdminRoute = location.pathname.startsWith("/admin");
  const isPrivacyRoute = location.pathname.startsWith("/privacy");

  const handleLogout = async () => {
    if (logout) {
      await logout();
    }
    navigate("/admin/login");
  };

  if (isCameraHome) {
    return (
      <div className="min-h-screen bg-white text-slate-900">
        <main className="mx-auto max-w-4xl px-4 py-8 sm:px-6">
          <Outlet />
        </main>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-6 py-4">
          <div className="flex items-center gap-3">
            <Link to="/" className="text-lg font-bold tracking-tight text-slate-900">
              GUESTRA
            </Link>
            <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
              iGrid Laboratory
            </span>
          </div>

          <div className="flex items-center gap-3 text-xs font-medium">
            <Link
              to="/"
              className={`rounded-lg px-2.5 py-1.5 transition ${
                !isAdminRoute && !isPrivacyRoute
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              Guest Kiosk
            </Link>
            <Link
              to="/privacy"
              className={`rounded-lg px-2.5 py-1.5 transition ${
                isPrivacyRoute
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              Privacy Center
            </Link>
            <Link
              to="/admin"
              className={`rounded-lg px-2.5 py-1.5 transition ${
                isAdminRoute
                  ? "bg-slate-900 text-white"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              Staff Portal
            </Link>
            {isAuthenticated && user && (
              <button
                type="button"
                onClick={handleLogout}
                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-slate-700 hover:bg-slate-100"
              >
                Sign Out
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10">
        <Outlet />
      </main>
    </div>
  );
}
