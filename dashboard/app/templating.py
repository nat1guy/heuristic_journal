from pathlib import Path

from fastapi.templating import Jinja2Templates
from jinja2 import (
    ChoiceLoader,
    Environment,
    FileSystemLoader,
    PrefixLoader,
    select_autoescape,
)

from app.contract import Module

CORE_TEMPLATES = Path(__file__).parent / "templates"


def build_templates(modules: list[Module]) -> Jinja2Templates:
    """Core templates at the root; each module's templates under '<slug>/'."""
    prefixed = {
        m.slug: FileSystemLoader(str(m.template_dir)) for m in modules if m.template_dir
    }
    env = Environment(
        loader=ChoiceLoader(
            [FileSystemLoader(str(CORE_TEMPLATES)), PrefixLoader(prefixed)]
        ),
        autoescape=select_autoescape(["html"]),
    )
    return Jinja2Templates(env=env)
