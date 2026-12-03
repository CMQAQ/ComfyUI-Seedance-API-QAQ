from .seedance_api_node import Seedance2APINode, SeedanceAssetUpload
from .seedance25_api_node import Seedance25APINode
from .seedream_api_node import SeedreamAPINode
from .seedream55_api_node import Seedream55APINode
from .seedaudio15_api_node import SeedAudio15APINode

WEB_DIRECTORY = "./web"

NODE_CLASS_MAPPINGS = {
    "Seedance2APINode": Seedance2APINode,
    "Seedance25APINode": Seedance25APINode,
    "SeedanceAssetUpload": SeedanceAssetUpload,
    "SeedreamAPINode": SeedreamAPINode,
    "Seedream55APINode": Seedream55APINode,
    "SeedAudio15APINode": SeedAudio15APINode,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "Seedance2APINode": "Seedance 2.0 API Video Gen",
    "Seedance25APINode": "Seedance 2.5 API Video Gen",
    "SeedanceAssetUpload": "Seedance Asset Upload",
    "SeedreamAPINode": "Seedream 5.0 / 4.x API Image Gen",
    "Seedream55APINode": "Seedream 5.5 API Image Gen",
    "SeedAudio15APINode": "Seed Audio 1.5 API Audio Gen",
}

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]
