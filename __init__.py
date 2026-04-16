from .seedance_api_node import Seedance2APINode, SeedanceAssetUpload

NODE_CLASS_MAPPINGS = {
    "Seedance2APINode": Seedance2APINode,
    "SeedanceAssetUpload": SeedanceAssetUpload,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "Seedance2APINode": "Seedance 2.0 API Video Gen",
    "SeedanceAssetUpload": "Seedance Asset Upload",
}

WEB_DIRECTORY = "./web"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]