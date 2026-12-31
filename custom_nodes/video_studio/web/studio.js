// Video Studio in ComfyUI: the agent on the right, and the icon on the left that opens the timeline editor.
import { app } from "../../scripts/app.js";
import { Agent } from "./agent.js";
import { el, icon, openEditor } from "./common.js";
import { openWorkflow } from "./graph.js";

let agent = null;
const TIP = "Agent: build workflows and make videos";
// The button of the agent is left of the profile. The tab bar layout "Legacy" has no such place, so there it is in the Run bar
const opener = el("button", { type: "button", className: "vs-open no-drag", title: TIP, "aria-label": "Agent", onclick: () => agent?.show() }, icon("sparkles"), el("span", {}, "Agent"));
const beside = () => { if (!opener.isConnected) document.querySelector('[data-testid="integrated-tab-bar-actions"]')?.prepend(opener); };
const tell = ({ message }) => app.extensionManager.toast.add({ severity: "error", summary: "Video Studio", detail: message, life: 8000 });
window.addEventListener("video_studio.workflow", ({ detail }) => { openWorkflow(detail).catch(tell); });

app.registerExtension({
  name: "video_studio",
  get actionBarButtons() { return app.extensionManager.setting.get("Comfy.UI.TabBarLayout") === "Legacy" ? [{ icon: "pi pi-sparkles", label: "Agent", tooltip: TIP, onClick: () => agent?.show() }] : []; },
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
