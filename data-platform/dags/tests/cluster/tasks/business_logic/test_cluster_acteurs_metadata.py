import pandas as pd
import pytest
from cluster.tasks.business_logic.misc.df_metadata_get import (
    COUNT_ACTEURS,
    COUNT_ACTEURS_CURRENT,
    COUNT_ACTEURS_NEW,
    COUNT_CLUSTERS,
    COUNT_CLUSTERS_CURRENT,
    COUNT_CLUSTERS_NET,
    df_metadata_get,
)


class TestClusterActeursMetadata:

    @pytest.fixture(scope="session")
    def df(self):
        return pd.DataFrame(
            [
                # Cluster 1 = 1 parent with 3 children, only 1 of them in the
                # cluster, + 1 new child
                ["c1", 3, "c1p", None, None],
                ["c1", 0, "c1d1", None, "c1p"],
                ["c1", 0, "c1r1", "c1p", "c1p"],
                # Cluster 2 = 2 parents with 3, 2 children: c2p1 kept, c2p2
                # deleted (its children move to c2p1) + 4 new children
                ["c2", 3, "c2p1", None, None],
                ["c2", 2, "c2p2", None, None],
                ["c2", 0, "c2p1r1", "c2p1", "c2p1"],
                ["c2", 0, "c2p1r2", "c2p1", "c2p1"],
                ["c2", 0, "c2p1r3", "c2p1", "c2p1"],
                ["c2", 0, "c2p2r1", "c2p2", "c2p1"],
                ["c2", 0, "c2p2r2", "c2p2", "c2p1"],
                ["c2", 0, "c2d1", None, "c2p1"],
                ["c2", 0, "c2d2", None, "c2p1"],
                ["c2", 0, "c2d3", None, "c2p1"],
                ["c2", 0, "c2d4", None, "c2p1"],
            ],
            columns=[
                "cluster_id",
                "nombre_enfants",
                "identifiant_unique",
                "parent_id_before",
                "parent_id",
            ],
        )

    @pytest.fixture(scope="session")
    def meta(self, df):
        return df_metadata_get(df)

    def test_nombre_clusters(self, meta):
        # Clusters 1 & 2
        assert meta[COUNT_CLUSTERS] == 2

    def test_nombre_clusters_existants(self, meta):
        # # parent existants = # clusters existants
        assert meta[COUNT_CLUSTERS_CURRENT] == 3

    def test_nombre_clusters_nouveaux(self, meta):
        # Normal d'avoir -1 car on a moins de
        # clusters que de parents existants
        assert meta[COUNT_CLUSTERS_NET] == -1

    def test_nombre_acteurs(self, meta):
        # Tous les enfants + orphelins
        assert meta[COUNT_ACTEURS] == 11

    def test_nombre_acteurs_deja_parent(self, meta):
        # Children of the chosen parent in the cluster: c1r1 + c2p1r1..3, not
        # the children of c1p outside the cluster nor those of c2p2 (deleted)
        assert meta[COUNT_ACTEURS_CURRENT] == 4

    def test_nombre_acteurs_nouveau_enfant(self, meta):
        # Orphans + children of the deleted parent
        assert meta[COUNT_ACTEURS_NEW] == 7
