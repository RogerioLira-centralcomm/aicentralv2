// The Reports menu, as a horizontal bar on the Ao vivo screen. Keep in step with NAV_GROUPS in
// frontend/reports-v1/main.jsx: same sections, same addresses.
export const NAV = [
  ["", [["Visão geral", "overview"]]],
  [
    "Jornadas",
    [
      ["Fluxos", "journey/flows"],
      ["Ao vivo (clássico)", "journey/live"],
      ["Ao vivo (novo)", null],
      ["Páginas", "journey/pages"],
      ["Comportamento do site", "journey"],
    ],
  ],
  ["", [["Mídia", "media"]]],
  ["Entregas", [["Relatórios", "reports"], ["Alertas", "alerts"]]],
  ["Medição", [["Sites e domínios", "supertag"], ["Fontes de dados", "data-sources"]]],
  [
    "Configurações",
    [
      ["Clientes e contas", "settings/accounts"],
      ["Acessos", "settings/access"],
      ["Link Tester", "tools/link-tester"],
    ],
  ],
];

/** Address of a menu item: the Reports page, scoped to the site on screen; `null` is this screen. */
export const navHref = (path, siteId) =>
  path === null
    ? `/connect/ao-vivo/${siteId}`
    : `/connect/app/${path}${siteId ? `?scope_site=${encodeURIComponent(siteId)}` : ""}`;
