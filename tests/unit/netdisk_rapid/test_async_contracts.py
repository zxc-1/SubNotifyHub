import inspect

from services.netdisk_rapid.ingest_executor import OpenListIngestExecutor
from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResolver
from services.netdisk_rapid.openlist_rapid_executor import OpenListRapidExecutor
from services.netdisk_rapid.openlist_transfer_executor import OpenListTransferExecutor
from services.netdisk_rapid.proof import ProofBuilder
from services.netdisk_rapid.range_reader import HttpRangeReader
from services.netdisk_rapid.targets.pan115 import Pan115NormalRapidStrategy
from services.netdisk_rapid.targets.pan115_open import Pan115OpenRapidStrategy


def test_network_facing_boundaries_are_async_ready():
    assert inspect.iscoroutinefunction(OpenListAdapter.object_for_input)
    assert inspect.iscoroutinefunction(OpenListAdapter.list_directory)
    assert inspect.iscoroutinefunction(OpenListFallbackResolver.resolve_dynamic_share)
    assert inspect.iscoroutinefunction(HttpRangeReader.read_range)
    assert inspect.iscoroutinefunction(RapidMaterialResolver.resolve_from_source)
    assert inspect.iscoroutinefunction(ProofBuilder.sign_val)
    assert inspect.iscoroutinefunction(Pan115NormalRapidStrategy.rapid_upload)
    assert inspect.iscoroutinefunction(Pan115OpenRapidStrategy.rapid_upload)
    assert inspect.iscoroutinefunction(OpenListRapidExecutor.attempt)
    assert inspect.iscoroutinefunction(OpenListTransferExecutor.execute)
    assert inspect.iscoroutinefunction(OpenListIngestExecutor.execute)
