import inspect

from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.native_probe import NativeProbeRegistry
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResolver
from services.netdisk_rapid.proof import ProofBuilder
from services.netdisk_rapid.range_reader import HttpRangeReader, PreflightDownload
from services.netdisk_rapid.same_provider import Pan115ShareReceiveStrategy
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy
from services.netdisk_rapid.upload_fallback import DisabledUploadFallback
from services.netdisk_rapid.usecase import NetdiskRapidUsecase


def test_network_facing_boundaries_are_async_ready():
    assert inspect.iscoroutinefunction(NativeProbeRegistry.probe)
    assert inspect.iscoroutinefunction(Pan115ShareReceiveStrategy.receive)
    assert inspect.iscoroutinefunction(OpenListAdapter.object_for_input)
    assert inspect.iscoroutinefunction(OpenListAdapter.list_directory)
    assert inspect.iscoroutinefunction(OpenListFallbackResolver.resolve_dynamic_share)
    assert inspect.iscoroutinefunction(HttpRangeReader.read_range)
    assert inspect.iscoroutinefunction(PreflightDownload.check)
    assert inspect.iscoroutinefunction(RapidMaterialResolver.resolve_from_source)
    assert inspect.iscoroutinefunction(ProofBuilder.sign_val)
    assert inspect.iscoroutinefunction(Pan115NormalRapidStrategy.rapid_upload)
    assert inspect.iscoroutinefunction(Pan115OpenRapidStrategy.rapid_upload)
    assert inspect.iscoroutinefunction(DisabledUploadFallback.upload)
    assert inspect.iscoroutinefunction(NetdiskRapidUsecase.transfer_share)
    assert inspect.iscoroutinefunction(NetdiskRapidUsecase.transfer_openlist)
    assert inspect.iscoroutinefunction(NetdiskRapidUsecase.transfer_openlist_directory)
