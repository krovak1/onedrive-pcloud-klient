package cz.marek.klient

import org.junit.Assert.*
import org.junit.Test

class DeletionTest {
    private val photos = listOf("a", "b", "c").map { Item(it, "", "$it.jpg", false) }

    @Test fun onlyPhotoClosesViewer() {
        assertNull(Show(photos.take(1), 0).without(setOf("a")))
    }

    @Test fun middleAndLastPage() {
        val next = Show(photos, 1).without(setOf("b"))!!
        assertEquals("c", next.items[next.index].id)
        val prev = next.without(setOf("c"))!!
        assertEquals("a", prev.items[prev.index].id)
    }

    @Test fun swipeDuringRequest() {
        val viewer = Show(photos, 0)
        viewer.currentPage = 2
        val next = viewer.without(setOf("a", "b"))!!
        assertEquals("c", next.items[next.index].id)
        assertEquals(3, viewer.items.size)
    }

    @Test fun failureOrUnrelatedDeletionLeavesViewerAlone() {
        val viewer = Show(photos, 1)
        assertSame(viewer, viewer.without(emptySet()))
        assertSame(viewer, viewer.without(setOf("other")))
    }

    @Test fun overlappingFileRequestsAndRetry() {
        val file = Item("doc", "", "text.pdf", false)
        val queue = PendingDeletes()
        val first = queue.reserve(listOf(file, file))
        assertEquals(listOf(file), first)
        assertEquals(photos, queue.reserve(photos + file))
        queue.release(first)
        assertEquals(listOf(file), queue.reserve(photos + file))
    }
}
