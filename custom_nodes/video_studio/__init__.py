"""Video Studio: describe a video, get the workflow, edit the result on a timeline."""
import importlib

from comfy_api.latest import ComfyExtension

WEB_DIRECTORY = "./web"


class VideoStudioExtension(ComfyExtension):
    async def get_node_list(self):
        from . import nodes
        importlib.import_module(".editor_routes", __name__)  # adds the web API to the server
        return [nodes.VideoStudioSave, nodes.VideoStudioTimeline, nodes.VideoStudioSpeak, nodes.VideoStudioTranscribe, nodes.VideoStudioClipTool]


async def comfy_entrypoint():
    return VideoStudioExtension()
