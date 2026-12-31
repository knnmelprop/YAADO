"""Terminal Assembly package.

Exports vehicle template generation and assembly utilities.
"""

from .airplane_parts import StartingPart, starting_airplane, starting_parts
from .template_generator import VehicleTemplateGenerator

__all__ = ["StartingPart", "VehicleTemplateGenerator", "starting_airplane", "starting_parts"]

