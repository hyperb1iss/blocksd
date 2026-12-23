import DefaultTheme from "vitepress/theme";
import { type Theme, useRouter } from "vitepress";
import type { Mermaid, MermaidConfig } from "mermaid";
import "./silkcircuit.css";

declare global {
  interface Window {
    renderMermaidNow?: () => Promise<void>;
  }
}

export default {
  extends: DefaultTheme,
  setup() {
    const router = useRouter();
    if (typeof window !== "undefined") {
      const isDarkMode = () =>
        document.documentElement.classList.contains("dark") ||
        document.documentElement.getAttribute("data-theme") === "dark";

      const lightThemeVariables = {
        background: "#faf8ff",
        primaryColor: "#f4f0ff",
        primaryBorderColor: "#7e2bd5",
        primaryTextColor: "#2b2540",
        lineColor: "#007f8e",
        secondaryColor: "#ffffff",
        tertiaryColor: "#ffffff",
        mainBkg: "#f4f0ff",
        nodeBorder: "#7e2bd5",
        clusterBkg: "#ffffff",
        clusterBorder: "#007f8e",
        edgeLabelBackground: "#ffffff",
        nodeTextColor: "#2b2540",
        titleColor: "#2b2540",
        actorBkg: "#f4f0ff",
        actorBorder: "#7e2bd5",
        actorTextColor: "#2b2540",
        actorLineColor: "#7e2bd5",
        signalColor: "#007f8e",
        signalTextColor: "#2b2540",
        labelBoxBkgColor: "#ffffff",
        labelBoxBorderColor: "#7e2bd5",
        labelTextColor: "#2b2540",
        loopTextColor: "#2b2540",
        noteBkgColor: "#ffffff",
        noteBorderColor: "#007f8e",
        noteTextColor: "#2b2540",
        fontSize: "16px",
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
      };

      const darkThemeVariables = {
        background: "#12101a",
        primaryColor: "#221e32",
        primaryBorderColor: "#e135ff",
        primaryTextColor: "#f8f8f2",
        lineColor: "#80ffea",
        secondaryColor: "#1a162a",
        tertiaryColor: "#1a162a",
        mainBkg: "#221e32",
        nodeBorder: "#e135ff",
        clusterBkg: "#1a162a",
        clusterBorder: "#80ffea",
        edgeLabelBackground: "#1a162a",
        nodeTextColor: "#f8f8f2",
        titleColor: "#f8f8f2",
        actorBkg: "#221e32",
        actorBorder: "#e135ff",
        actorTextColor: "#f8f8f2",
        actorLineColor: "#e135ff",
        signalColor: "#80ffea",
        signalTextColor: "#f8f8f2",
        labelBoxBkgColor: "#1a162a",
        labelBoxBorderColor: "#e135ff",
        labelTextColor: "#f8f8f2",
        loopTextColor: "#f8f8f2",
        noteBkgColor: "#1a162a",
        noteBorderColor: "#80ffea",
        noteTextColor: "#f8f8f2",
        fontSize: "16px",
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
      };

      const getMermaidConfig = (): MermaidConfig => ({
        startOnLoad: false,
        theme: "base",
        darkMode: isDarkMode(),
        themeVariables: isDarkMode() ? darkThemeVariables : lightThemeVariables,
        securityLevel: "loose" as const,
        flowchart: {
          htmlLabels: true,
          curve: "basis",
        },
      });

      let mermaidLoadPromise: Promise<Mermaid> | null = null;
      const ensureMermaid = async () => {
        if (!mermaidLoadPromise) {
          mermaidLoadPromise = import("mermaid").then((mod) => mod.default);
        }
        return mermaidLoadPromise;
      };

      const convertCodeFences = () => {
        let converted = 0;
        const wrappers = Array.from(
          document.querySelectorAll<HTMLDivElement>("div.language-mermaid"),
        );
        for (const wrap of wrappers) {
          const code = wrap.querySelector("code");
          const text = (code?.textContent ?? wrap.textContent ?? "").trim();
          if (!text) continue;
          const container = document.createElement("div");
          container.className = "mermaid-diagram";
          container.dataset.mermaidSource = text;
          container.textContent = text;
          wrap.replaceWith(container);
          converted++;
        }

        const pres = Array.from(
          document.querySelectorAll<HTMLPreElement>("pre"),
        );
        for (const pre of pres) {
          const code = pre.querySelector("code");
          const isMermaid =
            pre.className.includes("language-mermaid") ||
            code?.className.includes("language-mermaid");
          if (!isMermaid) continue;
          const text = (code?.textContent ?? pre.textContent ?? "").trim();
          if (!text) continue;
          const container = document.createElement("div");
          container.className = "mermaid-diagram";
          container.dataset.mermaidSource = text;
          container.textContent = text;
          pre.replaceWith(container);
          converted++;
        }

        return converted;
      };

      const resetExistingDiagrams = () => {
        let reset = 0;
        const diagrams =
          document.querySelectorAll<HTMLElement>(".mermaid-diagram");
        diagrams.forEach((diagram) => {
          const source = diagram.dataset.mermaidSource;
          if (!source) return;
          diagram.textContent = source;
          reset++;
        });
        return reset;
      };

      const renderMermaid = async (force = false) => {
        const newlyConverted = convertCodeFences();
        const resetCount = force ? resetExistingDiagrams() : 0;
        if (newlyConverted === 0 && resetCount === 0) return;
        try {
          const mermaid = await ensureMermaid();
          mermaid.initialize(getMermaidConfig());
          await mermaid.run({ querySelector: ".mermaid-diagram" });
          addZoomListeners();
        } catch (err) {
          console.warn("Mermaid failed to render:", err);
        }
      };

      window.renderMermaidNow = () => renderMermaid(true);

      const scheduleThemeRender = (() => {
        let timer: number | null = null;
        return () => {
          if (timer) window.clearTimeout(timer);
          timer = window.setTimeout(() => {
            timer = null;
            renderMermaid(true);
          }, 120);
        };
      })();

      const htmlElement = document.documentElement;
      const themeObserver = new MutationObserver((mutations) => {
        for (const mutation of mutations) {
          if (mutation.type === "attributes") {
            scheduleThemeRender();
            break;
          }
        }
      });
      themeObserver.observe(htmlElement, {
        attributes: true,
        attributeFilter: ["class", "data-theme"],
      });

      const mediaQuery = window.matchMedia("(prefers-color-scheme: dark)");
      if (typeof mediaQuery.addEventListener === "function") {
        mediaQuery.addEventListener("change", scheduleThemeRender);
      }

      const addZoomListeners = () => {
        setTimeout(() => {
          const diagrams = document.querySelectorAll(".mermaid-diagram");

          diagrams.forEach((diagram) => {
            const svg = diagram.querySelector("svg");
            if (!svg || svg.dataset.zoomEnabled) return;

            svg.dataset.zoomEnabled = "true";
            svg.style.cursor = "zoom-in";

            svg.addEventListener("click", () => {
              const modal = document.createElement("div");
              modal.className = "mermaid-zoom-modal active";

              const clonedSvg = svg.cloneNode(true) as SVGElement;
              modal.appendChild(clonedSvg);

              modal.addEventListener("click", () => {
                modal.remove();
              });

              const handleEscape = (e: KeyboardEvent) => {
                if (e.key === "Escape") {
                  modal.remove();
                  document.removeEventListener("keydown", handleEscape);
                }
              };
              document.addEventListener("keydown", handleEscape);

              document.body.appendChild(modal);
            });
          });
        }, 100);
      };

      if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", () => {
          setTimeout(renderMermaid, 100);
        });
      } else {
        setTimeout(renderMermaid, 100);
      }

      router.onAfterRouteChange = () => {
        requestAnimationFrame(() => renderMermaid());
      };
    }
  },
} satisfies Theme;
