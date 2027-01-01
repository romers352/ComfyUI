// Video Studio in ComfyUI: the agent on the right, and the icon on the left that opens the timeline editor.
import { app } from "../../scripts/app.js";
import { Agent } from "./agent.js";
import { el, icon, openEditor } from "./common.js";
import { openWorkflow } from "./graph.js";

let agent = null;
const TIP = "Agent: build workflows and make videos";
// The button of the agent is left of the profile. Without workflow tabs at the top there is no such place, so then it is in the Run bar
const opener = el("button", { type: "button", className: "vs-open no-drag", title: TIP, "aria-label": "Agent", onclick: () => agent?.show() }, icon("sparkles"), el("span", {}, "Agent"));
// For computers without a strong graphics card. The page that Colab itself shows does not need it
const COLAB = "https://colab.research.google.com/github/romers352/ComfyUI/blob/feat/video-studio/custom_nodes/video_studio/Video_Studio_Colab.ipynb";
const COLAB_TIP = "Open Video Studio in Google Colab, on a graphics card from Google";
const colab = /\.(colab\.dev|googleusercontent\.com|trycloudflare\.com)$/.test(location.hostname) ? [] : [el("a", { className: "vs-colab no-drag", href: COLAB, target: "_blank", rel: "noopener", title: COLAB_TIP, "aria-label": "Open in Google Colab" }, icon("google"), el("span", {}, "Colab"))];
// The App mode has a bar of its own, after the one of the graph, which stays in the page but is hidden
const beside = () => { const bar = [...document.querySelectorAll('[data-testid="integrated-tab-bar-actions"]')].at(-1); if (bar && opener.parentNode !== bar) bar.prepend(...colab, opener); };
const tabsAtTheTop = ({ setting }) => setting.get("Comfy.UI.TabBarLayout") !== "Legacy" && setting.get("Comfy.Workflow.WorkflowTabsPosition") !== "Sidebar";
const tell = ({ message }) => app.extensionManager.toast.add({ severity: "error", summary: "Video Studio", detail: message, life: 8000 });
window.addEventListener("video_studio.workflow", ({ detail }) => { openWorkflow(detail).catch(tell); });

app.registerExtension({
  name: "video_studio",
  get actionBarButtons() { return tabsAtTheTop(app.extensionManager) ? [] : [...colab.map((link) => ({ icon: "pi pi-google", label: "Colab", tooltip: COLAB_TIP, onClick: () => link.click() })), { icon: "pi pi-sparkles", label: "Agent", tooltip: TIP, onClick: () => agent?.show() }]; },
  setup() {
    for (const href of [new URL("./studio.css", import.meta.url).href, "/video_studio/editor/studio/shots.css"]) document.head.append(el("link", { rel: "stylesheet", href }));
    agent = new Agent((open) => { opener.ariaExpanded = open; });
    beside();
    new MutationObserver(beside).observe(document.body, { childList: true, subtree: true }); // ComfyUI makes its bars again, for example after the focus mode
    app.extensionManager.registerSidebarTab({
      id: "video_studio",
      icon: "pi pi-video",
      title: "Video Studio",
      tooltip: "Video Studio: open the editor",
      type: "custom",
      onToggle() {
        openEditor().catch(tell);
        return true; // done: ComfyUI opens no side panel then
      },
      render() {},
    });
  },
});
