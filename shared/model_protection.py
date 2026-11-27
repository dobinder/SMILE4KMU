
from abc import ABC, abstractmethod
from typing import Callable, Any, Tuple

class ModelProtection(ABC):
    """Base class for model execution wrappers (e.g., Encryption)."""

    @property
    def name(self) -> str:
        """Name used to select this protector via SMILE_PROTECTOR. Defaults to
        the class name; override only if you want a different handle."""
        return self.__class__.__name__

    def start(self):
        """Initialization logic (e.g., loading keys)."""
        pass

    def stop(self):
        """Cleanup logic (e.g., clearing memory)."""
        pass

    def bind_identity(self, crypto_dir, identity_name: str) -> None:
        """
        Tells the protector which SMILE identity it runs as and where the
        certificates and keys live (crypto_dir/<identity_name>.pem etc.), so a
        protector can use the PKI keys. Called after start() by the client and
        the service. No-op by default.
        """
        pass

    def configure(self, **options) -> None:
        """
        Sets behavior on an already-instantiated protector (e.g. decrypt-once
        mode). No-op by default so protectors that don't support any options
        don't have to implement this. Called after the protector is loaded
        and started, since load_extensions() instantiates with no args.
        """
        pass

    def protect_model(self, model_bytes: bytes) -> bytes:
        """Transform raw bytes for storage/transport."""
        raise NotImplementedError
    
    def run_secure(self, func: Callable, *args, **kwargs) -> Any:
        """
        Executes the function within a secure context.
        Must return the result of func(*args, **kwargs).
        """
        return func(*args, **kwargs)
    
    @abstractmethod
    def run_secure_model_check(
        self, 
        protected_bytes: bytes, 
        check_func: Callable[[bytes], Tuple[bool, str]]
    ) -> Tuple[bool, str]:
        """
        Decrypts the model in memory, passes the raw bytes to check_func,
        and returns the result. The raw bytes never leave this method's scope.
        """
        pass