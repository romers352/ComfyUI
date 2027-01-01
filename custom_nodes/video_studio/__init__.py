"""Video Studio: describe a video, get the workflow, edit the result on a timeline."""
import importlib
import os

from comfy_api.latest import ComfyExtension

WEB_DIRECTORY = "./web"


class VideoStudioExtension(ComfyExtension):
    async def get_node_list(self):
        from . import nodes
        importlib.import_module(".editor_routes", __name__)  # adds the web API to the server
        if key := os.environ.get("VIDEO_STUDIO_KEY"):  # set by the notebook
            from server import PromptServer
            from .guard import guard, keep_page_files
            PromptServer.instance.app.middlewares.insert(0, guard(key))
            PromptServer.instance.app.on_response_prepare.append(keep_page_files)
        return [nodes.VideoStudioSave, nodes.VideoStudioTimeline, nodes.VideoStudioSpeak, nodes.VideoStudioTranscribe, nodes.VideoStudioClipTool]


async def comfy_entrypoint():
    return VideoStudioExtension()
