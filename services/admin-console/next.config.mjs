/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  async redirects() {
    return [
      "/dashboard",
      "/reports",
      "/reports/:path*",
      "/security/summary",
      "/kb/authority",
      "/kb/authority-log",
      "/settings",
      "/settings/:path*",
    ]
      .map((source) => ({ source, destination: `/admin${source}`, permanent: true }))
      .concat(
        { source: "/admin/settings/stages", destination: "/admin/settings/workflows", permanent: true },
        { source: "/admin/settings/plans", destination: "/admin/settings/runbooks", permanent: true },
        { source: "/admin/settings/teams", destination: "/admin/settings/departments", permanent: true },
        { source: "/admin/settings/teams/:slug", destination: "/admin/settings/departments", permanent: true },
        { source: "/admin/reports/teams", destination: "/teams", permanent: true },
        { source: "/board", destination: "/tickets?view=open&layout=board", permanent: true },
        { source: "/tickets/:id/ai", destination: "/tickets/:id", permanent: true },
        { source: "/sla", destination: "/tickets?view=open&due_soon=true", permanent: true },
        { source: "/teams/:slug", destination: "/tickets?view=open&team=:slug", permanent: true },
      );
  },
};

export default nextConfig;
