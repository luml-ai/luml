"""The Docker and Kubernetes calls of a client update, about the client itself."""

import logging
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from luml_session_runner import docker, kubernetes
from luml_session_runner.client_update import (
    ANNOTATION,
    GUARD_LABEL,
    IDLE_SECONDS,
    OUTCOME,
    ChangedError,
    ClientContainer,
    Deployment,
    DockerHandover,
    GuardPlan,
    Handover,
    KubernetesHandover,
    NotClientError,
    PodImage,
    Records,
    annotated_reference,
    digest_of,
    guard,
    guard_label,
    update_limit,
    with_output,
)

CHECK_SECONDS = 120
# Enough lines to find the client's own among the logged Docker API calls.
OUTPUT_LINES = 100
# A lost guard pod is replaced this often; its plan keeps the deadline.
GUARD_REPLACEMENTS = 10
GUARD_KEPT_SECONDS = 300
GUARD_READY = Path("/tmp/luml-guard-ready")
PULL_FAILURES = ("ErrImagePull", "ImagePullBackOff", "InvalidImageName")
CONTAINER_NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}")
MOUNTED_FILES = ("/etc/hostname", "/etc/hosts", "/etc/resolv.conf")
logger = logging.getLogger(__name__)


def own_container_id(mountinfo: Path = Path("/proc/self/mountinfo")) -> str | None:
    """Docker mounts these files from its folder for this container, by full ID.

    This holds with any network mode and hostname, where the hostname would not.
    """
    try:
        lines = mountinfo.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        fields = line.split()
        if (
            len(fields) > 4
            and fields[4] in MOUNTED_FILES
            and (found := re.search(r"/containers/([0-9a-f]{64})/", fields[3]))
        ):
            return found[1]
    return None


def client_container(data: dict[str, Any]) -> ClientContainer:
    state = data["State"]
    return ClientContainer(
        id=data["Id"],
        name=data["Name"].removeprefix("/"),
        image=data["Image"],
        reference=data["Config"]["Image"],
        running=bool(state["Running"] and not state.get("Restarting")),
        created=state["Status"] == "created",
        restarts=int(data.get("RestartCount") or 0),
        labels=data["Config"].get("Labels") or {},
    )


def operator_env(env: list[str], previous: list[str], new: list[str]) -> list[str]:
    """Drop only entries the previous image set that the new image sets again."""
    defined = {entry.partition("=")[0] for entry in new}
    return [
        entry
        for entry in env
        if entry not in previous or entry.partition("=")[0] not in defined
    ]


def endpoint_settings(info: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The networks of the container with what the operator set on each."""
    mode = str(info["HostConfig"].get("NetworkMode") or "")
    if mode in ("host", "none") or mode.startswith("container:"):
        return {}
    short_id = info["Id"][:12]
    endpoints: dict[str, dict[str, Any]] = {}
    networks = (info.get("NetworkSettings") or {}).get("Networks") or {}
    for network, settings in networks.items():
        endpoint = {
            key: settings[key]
            for key in ("IPAMConfig", "Links", "DriverOpts")
            if settings.get(key)
        }
        aliases = [a for a in settings.get("Aliases") or [] if a != short_id]
        if aliases:
            endpoint["Aliases"] = aliases
        endpoints[network] = endpoint
    # The endpoint shows the address in use; the configuration only a set one.
    if (mac := info["Config"].get("MacAddress")) and mode in endpoints:
        endpoints[mode]["MacAddress"] = mac
    return endpoints


def demultiplex(data: bytes) -> bytes:
    # Without a terminal, Docker prefixes each chunk with an 8-byte header.
    output = b""
    while len(data) >= 8:
        size = int.from_bytes(data[4:8], "big")
        output += data[8 : 8 + size]
        data = data[8 + size :]
    return output


class DockerEngine:
    def inspect(self, name: str) -> dict[str, Any] | None:
        path = f"containers/{quote(name, safe='')}/json"
        response = docker.request("GET", path, allowed=(404,))
        return None if response.status_code == 404 else response.json()

    def find(self, name: str) -> ClientContainer | None:
        data = self.inspect(name)
        return None if data is None else client_container(data)

    def rename(self, container: str, name: str) -> None:
        docker.request("POST", f"containers/{container}/rename", params={"name": name})

    def image_config(self, image: str) -> dict[str, Any]:
        found = docker.request("GET", f"images/{image}/json", allowed=(404,))
        return (found.json().get("Config") or {}) if found.is_success else {}

    def clone(
        self, source: str, name: str, reference: str, labels: dict[str, str]
    ) -> str:
        """Create a container like the source, with the new image's defaults.

        What the operator set stays; what the previous image set gives way to what
        the new image sets.
        """
        info = self.inspect(source)
        if info is None:
            raise ValueError("the previous client container is gone")
        config = info["Config"]
        inherited = self.image_config(info["Image"])
        own_labels = {
            key: value
            for key, value in (config.get("Labels") or {}).items()
            if (inherited.get("Labels") or {}).get(key) != value
        }
        body: dict[str, object] = {
            "Image": reference,
            "Env": operator_env(
                config.get("Env") or [],
                inherited.get("Env") or [],
                self.image_config(reference).get("Env") or [],
            ),
            "Cmd": config.get("Cmd"),
            "Labels": own_labels | labels,
            "Tty": bool(config.get("Tty")),
            "OpenStdin": bool(config.get("OpenStdin")),
            "ExposedPorts": config.get("ExposedPorts"),
            "HostConfig": info["HostConfig"],
        }
        for key in ("User", "WorkingDir", "Entrypoint", "Healthcheck", "StopSignal"):
            if config.get(key) != inherited.get(key):
                body[key] = config.get(key)
        if config.get("StopTimeout") is not None:
            body["StopTimeout"] = config["StopTimeout"]
        # Docker names a container's host after its short ID unless told otherwise.
        if config.get("Hostname") and config["Hostname"] != info["Id"][:12]:
            body["Hostname"] = config["Hostname"]
        if config.get("Domainname"):
            body["Domainname"] = config["Domainname"]
        if endpoints := endpoint_settings(info):
            body["NetworkingConfig"] = {"EndpointsConfig": endpoints}
        response = docker.request(
            "POST", "containers/create", params={"name": name}, body=body
        )
        return str(response.json()["Id"])

    def start(self, container: str) -> None:
        docker.request("POST", f"containers/{container}/start", allowed=(304,))

    def remove(self, container: str) -> None:
        docker.request(
            "DELETE",
            f"containers/{container}",
            params={"force": "1"},
            allowed=(404, 409),
        )

    def output(self, container: str) -> str:
        info = self.inspect(container)
        if info is None:
            return ""
        logs = docker.request(
            "GET",
            f"containers/{container}/logs",
            params={"stdout": "1", "stderr": "1", "tail": str(OUTPUT_LINES)},
        ).content
        if not info["Config"].get("Tty"):
            logs = demultiplex(logs)
        return logs.decode(errors="replace")

    def resolve(self, reference: str) -> str:
        try:
            return docker.image_id(reference, pull=True, kind="client image")[0]
        except ValueError:
            raise ValueError(f"Could not pull the client image {reference}.") from None

    def check(self, probe: Path, image: str) -> str:
        try:
            passed, output = docker.DockerRuntime(probe).check_client(
                image, CHECK_SECONDS
            )
        except docker.StartError:
            raise NotClientError from None
        if not passed:
            raise ValueError(with_output("The client image failed its check.", output))
        return output


def client_spec(containers: list[dict[str, Any]]) -> dict[str, Any]:
    if len(containers) == 1:
        return containers[0]
    for container in containers:
        if container.get("name") == "client":
            return container
    raise ValueError("Could not find the client container")


class ClusterApi:
    def __init__(self, deployment: str, pod: str) -> None:
        self.name = deployment
        self.pod = pod

    def own(self) -> PodImage:
        pod = kubernetes.request("GET", f"/{self.pod}").json()
        container = client_spec(pod["spec"]["containers"])
        image = container["image"]
        annotations = pod["metadata"].get("annotations") or {}
        digest = None
        for status in pod.get("status", {}).get("containerStatuses", []):
            if status.get("name") == container["name"]:
                digest = digest_of(status.get("imageID", ""))
        return PodImage(
            image, annotated_reference(annotations.get(ANNOTATION), image), digest
        )

    def deployment_request(
        self, method: str, patch: dict[str, object] | None = None
    ) -> dict[str, Any]:
        try:
            return kubernetes.deployment_request(method, self.name, patch=patch).json()
        except kubernetes.StatusError as error:
            if error.status == 409:
                raise ChangedError(str(error)) from None
            if error.status == 403:
                verb = "get" if method == "GET" else "patch"
                raise ValueError(
                    f"Kubernetes does not allow the client to {verb} its Deployment "
                    f"{self.name}: its Role needs get and patch on deployments named "
                    f"{self.name} (see start-kubernetes.yaml)."
                ) from None
            raise

    def deployment(self) -> Deployment:
        data = self.deployment_request("GET")
        template = data["spec"]["template"]
        container = client_spec(template["spec"]["containers"])
        metadata = data["metadata"]
        return Deployment(
            image=container["image"],
            container=container["name"],
            recreate=data["spec"].get("strategy", {}).get("type") == "Recreate",
            annotation=(template["metadata"].get("annotations") or {}).get(ANNOTATION),
            version=str(metadata.get("resourceVersion") or ""),
            outcome=(metadata.get("annotations") or {}).get(OUTCOME),
        )

    def patch(
        self,
        container: str,
        image: str,
        annotation: str | None,
        *,
        outcome: str | None = None,
        version: str | None = None,
    ) -> None:
        template = {
            "metadata": {"annotations": {ANNOTATION: annotation}},
            "spec": {"containers": [{"name": container, "image": image}]},
        }
        body: dict[str, object] = {"spec": {"template": template}}
        metadata: dict[str, object] = {}
        if outcome is not None:
            metadata["annotations"] = {OUTCOME: outcome}
        if version:
            # A precondition: the API answers 409 if the Deployment changed since.
            metadata["resourceVersion"] = version
        if metadata:
            body["metadata"] = metadata
        self.deployment_request("PATCH", body)

    def mark(self, outcome: str, version: str) -> None:
        # On the Deployment, not its pod template: no rollout follows.
        metadata = {"resourceVersion": version, "annotations": {OUTCOME: outcome}}
        self.deployment_request("PATCH", {"metadata": metadata})

    def client_seen(self, image: str) -> bool:
        """Whether a pod of the Deployment runs, or ran, a client of the image."""
        selector = self.deployment_request("GET")["spec"]["selector"]
        labels = selector.get("matchLabels") or {}
        query = ",".join(f"{key}={value}" for key, value in labels.items())
        pods = kubernetes.request("GET", params={"labelSelector": query}).json()
        for pod in pods["items"]:
            container = client_spec(pod["spec"]["containers"])
            if container["image"] != image:
                continue
            for status in pod.get("status", {}).get("containerStatuses", []):
                if status.get("name") == container["name"] and (
                    "running" in (status.get("state") or {})
                    or "terminated" in (status.get("lastState") or {})
                ):
                    return True
        return False

    def start_guard(self, plan: GuardPlan, image: str, seconds: int) -> None:
        try:
            self.remove_guards()
            self.create_guard(plan, image, seconds)
            while time.time() < plan.deadline:
                job = kubernetes.jobs_request("GET", plan.job).json()
                if job.get("status", {}).get("ready"):
                    return
                time.sleep(1)
            raise ValueError("The rollback guard did not become ready")
        except kubernetes.StatusError as error:
            if error.status == 403:
                raise ValueError(
                    "Kubernetes does not allow the client to start the guard Job: "
                    "its Role needs create, get, list and delete on jobs (see "
                    "start-kubernetes.yaml)."
                ) from None
            raise

    def create_guard(self, plan: GuardPlan, image: str, seconds: int) -> None:
        account = os.getenv("LUML_RUNNER_SERVICE_ACCOUNT", "")
        if len(account) > 253 or not kubernetes.DNS_SUBDOMAIN.fullmatch(account):
            raise ValueError("Kubernetes requires LUML_RUNNER_SERVICE_ACCOUNT")
        plan = plan.model_copy(update={"deployment": self.name})
        labels = {GUARD_LABEL: guard_label(self.name)}
        container = {
            "name": "guard",
            "image": image,
            "args": ["--guard", plan.model_dump_json()],
            "readinessProbe": {
                "exec": {"command": ["test", "-f", str(GUARD_READY)]},
                "periodSeconds": 1,
            },
            "securityContext": {
                "allowPrivilegeEscalation": False,
                "capabilities": {"drop": ["ALL"]},
            },
        }
        pod = {
            "metadata": {"labels": labels},
            "spec": {
                "serviceAccountName": account,
                "automountServiceAccountToken": True,
                "enableServiceLinks": False,
                "restartPolicy": "OnFailure",
                "terminationGracePeriodSeconds": 1,
                "securityContext": {
                    "runAsNonRoot": True,
                    "seccompProfile": {"type": "RuntimeDefault"},
                },
                "containers": [container],
            },
        }
        # A Job replaces its pod when the pod is lost (eviction, drain, node loss).
        job: dict[str, object] = {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {"name": plan.job, "labels": labels},
            "spec": {
                "backoffLimit": GUARD_REPLACEMENTS,
                "activeDeadlineSeconds": seconds,
                "ttlSecondsAfterFinished": GUARD_KEPT_SECONDS,
                "template": pod,
            },
        }
        kubernetes.jobs_request("POST", body=job)

    def remove_guards(self) -> None:
        selector = f"{GUARD_LABEL}={guard_label(self.name)}"
        jobs = kubernetes.jobs_request("GET", params={"labelSelector": selector}).json()
        for job in jobs["items"]:
            kubernetes.jobs_request(
                "DELETE",
                job["metadata"]["name"],
                body={"propagationPolicy": "Background"},
                missing_ok=True,
            )

    def check(self, probe: Path, target: str) -> tuple[str, str]:
        try:
            passed, output, pinned = kubernetes.KubernetesRuntime(probe).check_client(
                target
            )
        except kubernetes.PodStartError as error:
            if error.reason in PULL_FAILURES:
                raise ValueError(f"Could not pull the client image {target}.") from None
            raise NotClientError from None
        if not passed:
            raise ValueError(with_output("The client image failed its check.", output))
        if not pinned:
            raise ValueError("Could not identify the client image digest")
        return pinned, output


def handover(data_dir: Path) -> Handover | None:
    records = Records(data_dir)
    runtime = os.getenv("LUML_RUNNER_RUNTIME", "local")
    if runtime == "kubernetes":
        deployment = os.getenv("LUML_RUNNER_DEPLOYMENT", "")
        pod = os.getenv("LUML_RUNNER_POD", "")
        if all(
            len(name) <= 253 and kubernetes.DNS_SUBDOMAIN.fullmatch(name)
            for name in (deployment, pod)
        ):
            return KubernetesHandover(
                records, ClusterApi(deployment, pod), pod, limit=update_limit()
            )
    elif runtime == "docker":
        slot = os.getenv("LUML_RUNNER_CONTAINER", "")
        me = own_container_id()
        if CONTAINER_NAME.fullmatch(slot) and me:
            return DockerHandover(
                records, DockerEngine(), me, slot, limit=update_limit()
            )
    return None


def run_guard(value: str) -> None:
    """The guard pod of a Kubernetes client update."""
    plan = GuardPlan.model_validate_json(value)
    api = ClusterApi(plan.deployment, plan.job)
    api.deployment()
    GUARD_READY.touch()
    logger.info(guard(api, plan))


def settle(data_dir: Path) -> bool:
    """Finish what a client update left at this start; True if it can update."""
    found = handover(data_dir)
    if found is None:
        return False
    while True:
        try:
            found.settle()
            return found.capable()
        except (OSError, ValueError, KeyError, TypeError) as error:
            # Without a record, nothing waits to be finished: start as usual.
            path = found.records.path
            if not path.exists() and not path.with_suffix(".corrupt").exists():
                logger.warning("Client updates are off: %s", error)
                return False
            logger.warning("Could not settle the client update, retrying: %s", error)
            time.sleep(IDLE_SECONDS)
