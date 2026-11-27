import importlib
import pkgutil
import logging
from typing import List, Optional, Type, TypeVar

T = TypeVar('T')

def load_extensions(package_name: str, base_class: Type[T]) -> List[T]:
    """
    Dynamically loads and instantiates all subclasses of `base_class` 
    found within `package_name`.
    """
    extensions = []
    try:
        package = importlib.import_module(package_name)
    except ImportError:
        logging.warning(f"Package '{package_name}' not found. Skipping extension loading.")
        return []

    # Walk through the package and sub-packages
    for _, name, is_pkg in pkgutil.walk_packages(package.__path__, package.__name__ + '.'):
        if not is_pkg:
            try:
                module = importlib.import_module(name)
                for attr_name in dir(module):
                    attr = getattr(module, attr_name)
                    
                    if (isinstance(attr, type) and 
                        issubclass(attr, base_class) and 
                        attr is not base_class):
                        
                        logging.info(f"Successfully loaded extension: {attr.__name__} from {name}")
                        extensions.append(attr()) # Instantiate
                        
            except Exception as e:
                logging.error(f"Failed to load module '{name}': {e}", exc_info=True)

    return extensions


def filter_named(items: List[T], enabled_names: Optional[List[str]], env_var_name: str) -> List[T]:
    """
    Filters a list of objects exposing a `.name` attribute down to `enabled_names`.
    `enabled_names=None` means "keep everything" (the default when the
    corresponding env var is unset).
    """
    if enabled_names is None:
        return items

    found_names = {item.name for item in items}
    for name in enabled_names:
        if name not in found_names:
            logging.warning(f"{env_var_name} lists '{name}', but no such check was discovered.")

    return [item for item in items if item.name in enabled_names]

def select_named(items: List[T], requested: Optional[str], env_var_name: str) -> Optional[T]:
    """
    Picks exactly one object exposing `.name` out of `items`.

    requested None, 0 found  -> None
    requested None, 1 found  -> that one (the historical behaviour)
    requested None, >1 found -> RuntimeError; the choice would be arbitrary,
                               and for a protector an arbitrary choice is a
                               security decision made by directory order.
    requested set            -> the match, or RuntimeError listing what exists.
    """
    if requested:
        for item in items:
            if item.name == requested:
                return item
        found = [item.name for item in items] or ["<none>"]
        raise RuntimeError(
            f"{env_var_name} requests '{requested}', but the discovered "
            f"extensions are: {found}."
        )

    if not items:
        return None
    if len(items) > 1:
        found = [item.name for item in items]
        raise RuntimeError(
            f"Multiple extensions found {found} and {env_var_name} is unset, "
            f"so the choice would be arbitrary. Set {env_var_name} to one of them."
        )
    return items[0]
