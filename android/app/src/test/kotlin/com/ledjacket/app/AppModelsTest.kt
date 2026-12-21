package com.ledjacket.app

import com.ledjacket.app.model.MusicSnapshot
import com.ledjacket.app.model.SampleCatalog
import com.ledjacket.app.model.SyntheticJacketLayout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class AppModelsTest {

  @Test
  fun catalogIdsAreUniqueAndNonEmpty() {
    val ids = SampleCatalog.items.map { it.id }
    assertTrue(ids.isNotEmpty())
    assertEquals(ids.size, ids.toSet().size)
  }

  @Test
  fun syntheticJacketLayoutHasValidBoundsAndNodes() {
    val tris = SyntheticJacketLayout.triangles
    assertTrue("Expected triangles", tris.isNotEmpty())
    assertTrue("Expected both front and back", tris.any { it.isFront } && tris.any { !it.isFront })
    assertTrue(tris.all { it.cx in 0f..1f && it.cy in 0f..1f && it.u in 0f..1f && it.v in 0f..1f })
    assertTrue(SyntheticJacketLayout.nodeCount > 20)
  }

  @Test
  fun musicSnapshotLabelsMatchConventions() {
    assertEquals("--", MusicSnapshot(keyRoot = -1).keyLabel)
    assertEquals("Am", MusicSnapshot(keyRoot = 9, keyMinor = true).keyLabel)
    assertEquals("C", MusicSnapshot(keyRoot = 0, keyMinor = false).keyLabel)
    assertEquals("DROP", MusicSnapshot(sectionIndex = 3).sectionLabel)
    assertEquals("BUILD", MusicSnapshot(sectionIndex = 2).sectionLabel)
  }
}
