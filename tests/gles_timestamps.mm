// This executable exercises the simulator archive directly, before any host filtering.
#include "drivers/gles3/storage/utilities.h"
#import <OpenGLES/EAGL.h>
#include <cstdio>
#include <malloc/malloc.h>

// Give fresh query-sized allocations a known nonzero pattern. A clean heap
// can hide the bug. This override is linked only into the test executable.
// Equal start and end values cancel. Space adjacent samples one ms apart
// so a missed initialization also creates a believable false interval.
static uint64_t sample(uint32_t i) {
    return (i + 1) * 1000000ULL;
}

extern "C" void *malloc(size_t size) {
    void *memory = malloc_zone_malloc(malloc_default_zone(), size);
    if (memory && size == MAX_QUERIES * sizeof(uint64_t)) {
        for (uint32_t i = 0; i < MAX_QUERIES; ++i) {
            static_cast<uint64_t *>(memory)[i] = sample(i);
        }
    }
    return memory;
}

// The packaged check must still challenge initialization when upstream has
// absorbed the fix and the negative control is no longer available.
static bool pattern_is_active() {
    void *volatile memory = malloc(MAX_QUERIES * sizeof(uint64_t));
    if (!memory) {
        return false;
    }
    bool ok = true;
    for (uint32_t i = 0; i < MAX_QUERIES; ++i) {
        ok &= static_cast<volatile uint64_t *>(memory)[i] == sample(i);
    }
    free(memory);
    return ok;
}

int main() {
    if (!pattern_is_active()) {
        return 4;
    }
    @autoreleasepool {
        EAGLContext *context = [[EAGLContext alloc] initWithAPI:kEAGLRenderingAPIOpenGLES3];
        if (!context || ![EAGLContext setCurrentContext:context]) {
            return 2;
        }

        GLES3::Utilities timing;
        if (glGetError() != GL_NO_ERROR) {
            return 3;
        }
        unsigned zero = 0;
        unsigned dirty = 0;
        // Native GLES publishes the count without writing any GPU results.
        // Expose every slot to the getter without starting a scene or OS clock.
        for (uint32_t i = 0; i < FRAME_COUNT; ++i) {
            timing.frame = i;
            timing.frames[i].timestamp_result_count = timing.max_timestamp_query_elements;
            for (uint32_t j = 0; j < timing.max_timestamp_query_elements; ++j) {
                const uint64_t value = timing.get_captured_timestamp_gpu_time(j);
                zero += value == 0;
                dirty += value == sample(j);
            }
        }
        printf("%u %u %u\n", FRAME_COUNT * timing.max_timestamp_query_elements, zero, dirty);
    }
    return 0;
}
