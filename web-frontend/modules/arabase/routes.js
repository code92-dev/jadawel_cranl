import path from 'path'

export const routes = [
  {
    // Where Labib sends someone who connects it or signs in with it.
    // docs/LABIB_ACCOUNT.md.
    name: 'arabase-labib',
    path: '/labib',
    file: path.resolve(__dirname, 'pages/labib.vue'),
  },
  {
    // Where an AI app sends the person who signs it in. docs/MCP_SIGN_IN.md.
    name: 'arabase-mcp-authorize',
    path: '/mcp-authorize/:request?',
    file: path.resolve(__dirname, 'pages/mcpAuthorize.vue'),
  },
  {
    // Registered here rather than in core/routes.js so the whole Backup section
    // stays inside the fork's own module.
    name: 'admin-backup',
    path: '/admin/backup',
    file: path.resolve(__dirname, 'pages/adminBackup.vue'),
    meta: { layout: 'app', middleware: 'staff' },
  },
  {
    // "My dashboards" (لوحاتي): the user's own collection, and one of its
    // dashboards opened full size. docs/MY_DASHBOARDS.md.
    name: 'arabase-my-dashboards',
    path: '/my-dashboards',
    file: path.resolve(__dirname, 'pages/myDashboards.vue'),
  },
  {
    name: 'arabase-my-dashboard',
    path: '/my-dashboards/:savedDashboardId',
    file: path.resolve(__dirname, 'pages/myDashboard.vue'),
  },
  {
    // Every workspace with its members, from the app-wide tools menu.
    name: 'arabase-workspace-members',
    path: '/members',
    file: path.resolve(__dirname, 'pages/workspaceMembers.vue'),
  },
  {
    name: 'arabase-public-dashboard',
    path: '/public/dashboard/:slug',
    file: path.resolve(__dirname, 'pages/publicDashboard.vue'),
  },
  {
    name: 'arabase-public-dashboard-auth',
    path: '/public/dashboard/:slug/auth',
    file: path.resolve(__dirname, 'pages/publicDashboardLogin.vue'),
  },
  {
    // A page on its own, without Jadawel's menus, for people with an account.
    name: 'arabase-page-app',
    path: '/page/:viewId(\\d+)',
    file: path.resolve(__dirname, 'pages/pageApp.vue'),
  },
  {
    // The password prompt is core's `database-public-view-auth`, reused as-is:
    // it is generic over the slug, so a page view needs no login page of its own.
    name: 'arabase-public-page-view',
    path: '/public/page/:slug',
    file: path.resolve(__dirname, 'pages/publicPageView.vue'),
  },
]
