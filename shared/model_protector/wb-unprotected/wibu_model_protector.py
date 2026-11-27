import errno
import os
import sys
import logging
import shutil
import pickle
from typing import Any, Callable, Dict, Tuple
import subprocess
import pathlib
import tempfile

from yaml import load, dump, Loader

from shared.model_protection import ModelProtection

# Parent of the per-call temp dirs; None means the system temp dir
_tmp_root = None
_xp_target_name = "model-wb"
_xp_exe = os.getenv("XP_EXE", default="/usr/share/AxProtector/python_nc/AxProtector.py")
_xp_target_config_template_path = os.path.join(  # NOTE: in its protected state, this code is executed from one folder higher
    pathlib.Path(__file__).parent, "wb-unprotected", "encrypt_model.WibuCpsConf.template")
_xp_target_config_name = "encrypt_model.WibuCpsConf"
_unprotected_reader_build_context = os.path.join(
    pathlib.Path(__file__).parent, "wb-unprotected", "unprotected_reader")
_unprotected_reader_tag = 'unprotected-reader:latest'


class WibuModelProtection(ModelProtection):
    """Wibu class for model execution wrappers."""

    def __init__(self, key: int = 123):
        self._decrypt_once = False
        # id(encrypted_bytes) -> (encrypted_bytes, decrypted_model). Keeping the
        # original bytes object alongside the id guards against a stale hit if
        # that id were ever reused for an unrelated object.
        self._plaintext_cache: Dict[int, Tuple[bytes, Any]] = {}

    def configure(self, decrypt_once: bool = False) -> None:
        """
        decrypt_once=True: decrypt each distinct model at most once and keep
        it in memory for reuse, instead of decrypting/wiping on every call.
        Trades the "always wipe" security posture for speed on repeated calls.
        """
        self._decrypt_once = decrypt_once
        if not decrypt_once:
            self._plaintext_cache.clear()

    def start(self): 
        """Initialization logic (e.g., loading keys)."""
        if _xp_exe is None:
            raise ValueError("Env var XP_EXE not set. See readme.")
        if not os.path.isfile(_xp_exe):
            raise ValueError(f"Value of env var XP_EXE '{_xp_exe}' is not a valid file path.")
        
        # more optional checks (e.g. checking presense of licences)

    def stop(self):
        """Cleanup logic (e.g., clearing memory)."""
        self._plaintext_cache.clear()

    def protect_model(self, model_bytes: bytes) -> bytes:
        """Transform raw bytes for storage/transport."""
        # AxProtector requires the following workflow: save model to file -> encrypt -> load encrypted as bytes -> return bytes
        # NOTE: Encryption of a bytestream from Memory is possible using CM API. However, it would be much more effort.
        tmp_dir = self._new_tmp_dir()
        try:
            protected_dir = os.path.join(tmp_dir, "wb-protected")
            encrypted_dir = os.path.join(tmp_dir, "wb-protected-enc")
            self._create_folder(path=protected_dir)
            self._create_folder(path=encrypted_dir)

            # 1. Write to file
            model_path = os.path.join(protected_dir, _xp_target_name)
            with open(model_path, "wb") as f:
                f.write(model_bytes)
            del model_bytes
            # 2.1 Write encryption config
            xp_config_path = os.path.join(tmp_dir, _xp_target_config_name)
            self._write_wibucpsconf(
                template_path=_xp_target_config_template_path,
                target_path=xp_config_path,
                config_update={ 
                    "FilesToEncrypt":{
                        "Input": model_path,
                        "OutputFolder": encrypted_dir}
                }
            )
            # 2.2 Encrypt file
            logging.info("AxProtector: Encryption in progress")
            outp = subprocess.check_output([
                sys.executable,  # same interpreter, independent of PATH / venv activation
                _xp_exe,
                xp_config_path
            ])
            logging.info(outp)
            # 3. Load encrypted file
            model_encrypted_path = os.path.join(encrypted_dir, _xp_target_name)
            # NOTE: as a Python-based reading of the file leads AxProtector to kick in and decrypt, 
            #   a container takes care of reading the encrypted bytes
            model_bytes_encrypted = unprotected_read(
                file_path=model_encrypted_path,
                build_context_path=_unprotected_reader_build_context,
                image_tag=_unprotected_reader_tag)
            # NOTE: print(pickle.loads(model_bytes_encrypted))  # EXPECTED: _pickle.UnpicklingError: invalid load key, 'W'.
            # 4. Return
            return model_bytes_encrypted
        finally:
            self._delete_folder(path=tmp_dir)
    
    def run_secure(self, encrypted_bytes: bytes, method_name: str, *args, **kwargs) -> Any:
        """
        Executes the function within a secure context.
        Must return the result of func(*args, **kwargs).
        When decrypt_once is enabled (see configure()), the inflate step is
        skipped on repeat calls for the same model and the wipe step is
        skipped entirely - the plaintext model is kept in _plaintext_cache
        until stop() or configure(decrypt_once=False) is called.
        """
        if self._decrypt_once:
            cache_key = id(encrypted_bytes)
            cached = self._plaintext_cache.get(cache_key)
            if cached is not None and cached[0] is encrypted_bytes:
                temp_model = cached[1]
            else:
                temp_model = self._decrypt_and_inflate(encrypted_bytes=encrypted_bytes)
                self._plaintext_cache[cache_key] = (encrypted_bytes, temp_model)
        else:
            temp_model = self._decrypt_and_inflate(encrypted_bytes=encrypted_bytes)

        logging.info(f"WibuModelProtection: Executing '{method_name}' in secure scope.")
        if not hasattr(temp_model, method_name):
            raise AttributeError(f"The decrypted model has no method named '{method_name}'")
        method = getattr(temp_model, method_name)
        return method(*args, **kwargs)
    
    def run_secure_model_check(
            self,
            protected_bytes: bytes,
            check_func: Callable[[bytes], Tuple[bool, str]]) -> Tuple[bool, str]:
        """
        Decrypts the model in memory, passes the raw bytes to check_func and
        returns its result. The model is never deserialized here: the checks
        (e.g. PickleScanCheck) exist to vet it before anything unpickles it.
        Fails closed: a model that cannot be decrypted is rejected.
        """
        try:
            raw_bytes = self._decrypt(encrypted_bytes=protected_bytes)
        except Exception as e:
            logging.error(f"WibuModelProtection: Model check aborted, decryption failed: {e}")
            return False, f"WibuModelProtection: {e}"

        try:
            return check_func(raw_bytes)
        finally:
            del raw_bytes

    def _decrypt(self, encrypted_bytes: bytes) -> bytes:
        """Decrypt into a temporary byte buffer. Note: this is where the model
        'exists' in RAM in plaintext."""
        tmp_dir = self._new_tmp_dir()
        try:
            # 1. Write to file
            model_encrypted_path = os.path.join(tmp_dir, _xp_target_name)
            with open(model_encrypted_path, "wb") as f:
                f.write(encrypted_bytes)
            # 2. Decrypt (AxProtector jumps in automatically but needs the file on disk)
            try:
                logging.info("AxProtector: Decryption in progress")
                with open(model_encrypted_path, "rb") as f:
                    model_bytes = f.read()
            except OSError as e:
                if e.errno == errno.EIO:
                    # AxProtector reports a missing/unavailable license as EIO on read
                    msg = (f"no usable license {_model_license_id()} on this host "
                           f"(AxProtector returned EIO; check 'cmu -x')")
                else:
                    msg = f"reading the encrypted model failed: {e}"
                logging.error(f"AxProtector: {msg}")
                raise RuntimeError(f"Decryption failed: {msg}") from e
            # 3. Without a usable license, AxProtector may hand back the file
            #    unchanged instead of raising
            if model_bytes == encrypted_bytes:
                logging.error("AxProtector: Model bytes are unchanged after reading.")
                raise RuntimeError("Decryption failed: model is still encrypted. Check license.")
            return model_bytes
        finally:
            self._delete_folder(path=tmp_dir)

    def _decrypt_and_inflate(self, encrypted_bytes: bytes) -> Any:
        """Decrypt and re-inflate the Python object."""
        # see client\models.py -> _create_checked_method requires workflow: Decrypt -> Load -> Call -> Wipe
        model_bytes = self._decrypt(encrypted_bytes=encrypted_bytes)
        try:
            return pickle.loads(model_bytes)
        except Exception as e:
            logging.error("WibuModelProtection: Failed to deserialize decrypted model.")
            raise RuntimeError("Decryption/Deserialization failed. Check key consistency.") from e

    def _new_tmp_dir(self) -> str:
        """Private temp dir per call, so concurrent calls (e.g. parallel
        uploads on the server) never share or delete each other's files."""
        logging.debug("Creating temporary wibu folder.")
        return tempfile.mkdtemp(prefix="wb-tmp-", dir=_tmp_root)

    def _create_folder(
            self,
            path: str,
            ignore_folder_vc: bool = True) -> None:
        logging.debug("Creating temporary wibu folder.")
        os.makedirs(path, exist_ok=True)

        if ignore_folder_vc:
            with open(os.path.join(path, ".gitignore"), "w") as f:
                f.write("*")

    def _delete_folder(self, path: str) -> None:
        if os.path.exists(path):
            logging.debug("Deleting temporary wibu folder.")
            try:
                shutil.rmtree(path)
            except PermissionError:
                logging.warning("Could not delete temporary wibu folder.")

    def _write_wibucpsconf(
            self,
            template_path: str,
            target_path: str,
            config_update: dict) -> None:
        with open(template_path, "r") as f:
            template = load(stream=f, Loader=Loader)

        template.update(config_update)

        with open(target_path, "w") as f:
            dump(data=template, stream=f, sort_keys=False)

def _model_license_id() -> str:
    """FirmCode:ProductCode of the license models are encrypted with, read from
    the encryption template so error messages name the license actually used."""
    try:
        with open(_xp_target_config_template_path, "r") as f:
            lic = load(stream=f, Loader=Loader)["Licenses"][0]
        return f"{lic['FirmCode']}:{lic['ProductCode']}"
    except Exception:
        return "for model decryption"

def unprotected_read(
        file_path: str,
        build_context_path: str,
        image_tag: str,
        timeout: float = 30.0) -> bytes:
    reader = os.path.join(build_context_path, 'reader')
    if os.path.exists(reader):
        logging.info(f'Using compiled reader at {reader}.')
        try:
            p = subprocess.run(
                [str(reader), str(file_path)],
                capture_output=True,
                timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f'reader timed out after {timeout}s on {file_path}') from exc
        if p.returncode != 0:
            raise RuntimeError(p.stderr.decode('utf-8', errors='replace'))
        return p.stdout 
    else:
        logging.info('Falling back to docker approach.')
        here = pathlib.Path(__file__).resolve().parent
        read_folder = pathlib.Path(file_path).resolve().parent
        read_file_name = pathlib.Path(file_path).name
        # build container
        cmd = ['docker', 'build', '-t', image_tag, '.']
        p = subprocess.run(cmd, cwd=build_context_path, capture_output=True)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.decode('utf-8', errors='replace'))
        # run container
        cmd = ['docker', 'run', '--name', 'SMILE-unprot-read', '--rm', '--mount', f'type=bind,src={read_folder},dst=/in,readonly', image_tag, f'/in/{read_file_name}']
        p = subprocess.run(cmd, cwd=here, capture_output=True)
        if p.returncode != 0:
            raise RuntimeError(p.stderr.decode('utf-8', errors='replace'))
        return p.stdout  # NOTE: .decode('utf-8', errors='replace') would return str
