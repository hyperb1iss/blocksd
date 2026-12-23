import { defineConfig } from "vitepress";

const description =
  "An open source daemon that keeps ROLI Blocks alive on Linux, macOS, and Windows.";
const card = "https://hyperb1iss.github.io/blocksd/brand/repo-card.png";

export default defineConfig({
  title: "blocksd",
  description,
  base: "/blocksd/",
  lastUpdated: true,

  head: [
    [
      "link",
      { rel: "icon", type: "image/svg+xml", href: "/blocksd/favicon.svg" },
    ],
    ["meta", { name: "theme-color", content: "#e135ff" }],
    ["meta", { property: "og:type", content: "website" }],
    ["meta", { property: "og:title", content: "blocksd" }],
    ["meta", { property: "og:description", content: description }],
    ["meta", { property: "og:site_name", content: "blocksd" }],
    ["meta", { property: "og:image", content: card }],
    ["meta", { property: "og:image:width", content: "1280" }],
    ["meta", { property: "og:image:height", content: "640" }],
    [
      "meta",
      {
        property: "og:image:alt",
        content: "blocksd logo beside a Lightpad joined to a LUMI Keys Block",
      },
    ],
    ["meta", { name: "twitter:card", content: "summary_large_image" }],
  ],

  themeConfig: {
    logo: { light: "/brand/mark-light.svg", dark: "/brand/mark.svg" },

    nav: [
      { text: "Guide", link: "/guide/" },
      {
        text: "Reference",
        items: [
          { text: "CLI Commands", link: "/reference/cli" },
          { text: "External API", link: "/reference/api" },
          { text: "Supported Devices", link: "/reference/devices" },
        ],
      },
      { text: "Protocol", link: "/protocol/" },
      { text: "Architecture", link: "/architecture/" },
      { text: "Troubleshooting", link: "/troubleshooting" },
    ],

    sidebar: {
      "/guide/": [
        {
          text: "Getting Started",
          items: [
            { text: "Introduction", link: "/guide/" },
            { text: "Installation", link: "/guide/installation" },
            { text: "Quick Start", link: "/guide/quick-start" },
            { text: "Configuration", link: "/guide/configuration" },
            { text: "Web Dashboard", link: "/guide/web-dashboard" },
            { text: "System Tray", link: "/guide/tray" },
            { text: "LittleFoot Programs", link: "/guide/programs" },
          ],
        },
      ],
      "/reference/": [
        {
          text: "Reference",
          items: [
            { text: "CLI Commands", link: "/reference/cli" },
            { text: "External API", link: "/reference/api" },
            { text: "Supported Devices", link: "/reference/devices" },
          ],
        },
      ],
      "/protocol/": [
        {
          text: "ROLI Blocks Protocol",
          items: [
            { text: "Overview", link: "/protocol/" },
            { text: "SysEx Framing", link: "/protocol/sysex-framing" },
            { text: "Message Types", link: "/protocol/messages" },
            { text: "Topology", link: "/protocol/topology" },
            { text: "Connection Lifecycle", link: "/protocol/lifecycle" },
          ],
        },
      ],
      "/architecture/": [
        {
          text: "Architecture",
          items: [
            { text: "Overview", link: "/architecture/" },
            { text: "Module Structure", link: "/architecture/modules" },
            { text: "Data Flow", link: "/architecture/data-flow" },
            { text: "LittleFoot VM", link: "/architecture/littlefoot" },
          ],
        },
        {
          text: "Project",
          items: [{ text: "Logo and Colors", link: "/brand" }],
        },
      ],
    },

    editLink: {
      pattern: "https://github.com/hyperb1iss/blocksd/edit/main/docs/:path",
      text: "Edit this page on GitHub",
    },

    socialLinks: [
      { icon: "github", link: "https://github.com/hyperb1iss/blocksd" },
    ],

    footer: {
      message: "Released under the ISC License.",
      copyright: "Copyright \u00a9 2026 Stefanie Jane",
    },

    search: {
      provider: "local",
    },
  },

  markdown: {
    theme: {
      light: "github-light",
      dark: "one-dark-pro",
    },
  },
});
