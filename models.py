"""Local, optional providers. Adapters see copies of a crop only."""
from typing import Protocol
import numpy as np

class Refiner(Protocol):
    def predict(self, rgb: np.ndarray, mask: np.ndarray,
                points: list[tuple[int,int,bool]], category: int) -> np.ndarray:
        """Input HxWx3 RGB, HxW classes, local (x,y,positive), class 1/2.
        Return HxW uint8 classes 0..2. No file paths or persistence."""
        ...

def providers() -> dict[str, Refiner]:
    # Import trusted local adapters here. Leave empty for a model-free editor.
    return {}

def propose(provider, rgb, mask, points, category):
    result=provider.predict(rgb.copy(),mask.copy(),points,category)
    if not isinstance(result,np.ndarray) or result.dtype!=np.uint8 or result.shape!=mask.shape or result.max()>2:
        raise ValueError("模型输出尺寸、类型或类别不正确")
    return result.copy()
