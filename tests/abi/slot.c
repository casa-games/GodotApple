/* Standalone GDExtension ABI test, restricted to the 64-bit Godot 4.8 API.
 * Return slots always have room for a full eight-byte result. */
#include "gdextension_interface.h"
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

_Static_assert(sizeof(void *) == 8, "requires 64-bit Godot");
static GDExtensionInterfaceGetProcAddress resolve;
static GDExtensionClassLibraryPtr library;
static GDExtensionInterfaceStringNameNewWithUtf8Chars make_name;
static GDExtensionPtrDestructor drop_name;
static GDExtensionInterfaceClassdbGetMethodBind find_method;
static GDExtensionInterfaceObjectMethodBindPtrcall invoke;
static int failures;

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "CHECK FAILED at %d: %s\n", __LINE__, #x); failures++; } } while (0)
#define GET(type, key) __builtin_bit_cast(GDExtensionInterface##type, resolve(#key))

static GDExtensionMethodBindPtr bind_method(const char *owner, const char *method, int64_t hash) {
    uint64_t cls, name;
    make_name(&cls, owner);
    make_name(&name, method);
    GDExtensionMethodBindPtr binding = find_method(&cls, &name, hash);
    drop_name(&name);
    drop_name(&cls);
    return binding;
}

static void guarded_call(void *object, GDExtensionMethodBindPtr method, const char *name, int64_t expected, int bytes) {
    _Alignas(8) uint64_t slots[3] = { UINT64_C(0x1234dead4321beef), UINT64_C(0xa5a5a5a5a5a5a5a5), UINT64_C(0x4321beef1234dead) };
    const uint64_t initial = slots[1];
    invoke(method, object, NULL, &slots[1]);
    const int guards_ok = slots[0] == UINT64_C(0x1234dead4321beef) && slots[2] == UINT64_C(0x4321beef1234dead);
    unsigned changed = 0;
    uint64_t delta = slots[1] ^ initial;
    for (int i = 0; i < 8; i++) changed += ((delta >> (8*i)) & 0xff) != 0;
    printf("SLOT method=%s expected=%" PRId64 " before=%016" PRIx64 " after=%016" PRIx64 " changed_bytes=%u guards_ok=%d\n", name, expected, initial, slots[1], changed, guards_ok);
    CHECK(guards_ok);
    CHECK(changed == (unsigned)bytes);
    CHECK(slots[1] == (bytes == 8 ? (uint64_t)expected : ((initial & ~UINT64_C(255)) | (uint64_t)expected)));
}

static void test(void *data, GDExtensionInitializationLevel level) {
    (void)data;
    if (level != GDEXTENSION_INITIALIZATION_SCENE) return;
    // In a separate process, check the running resolver rather than assuming
    // every symbol in the editor's JSON description is actually registered.
    const char *inventory = getenv("GODOTAPPLE_ABI_INVENTORY");
    if (inventory) {
        FILE *names = fopen(inventory, "r");
        CHECK(names);
        if (!names) return;
        char name[256];
        while (fscanf(names, "%255s", name) == 1) {
            printf("INTERFACE %s %d\n", name, resolve(name) != NULL);
        }
        fclose(names);
        return;
    }
    make_name = GET(StringNameNewWithUtf8Chars, string_name_new_with_utf8_chars);
    GDExtensionInterfaceVariantGetPtrDestructor destructor = GET(VariantGetPtrDestructor, variant_get_ptr_destructor);
    GDExtensionInterfaceVariantGetPtrConstructor constructor = GET(VariantGetPtrConstructor, variant_get_ptr_constructor);
    find_method = GET(ClassdbGetMethodBind, classdb_get_method_bind);
    invoke = GET(ObjectMethodBindPtrcall, object_method_bind_ptrcall);
    GDExtensionInterfaceClassdbConstructObject3 construct = GET(ClassdbConstructObject3, classdb_construct_object3);
    GDExtensionInterfaceObjectGetClassName get_name = GET(ObjectGetClassName, object_get_class_name);
    GDExtensionInterfaceObjectDestroy destroy = GET(ObjectDestroy, object_destroy);
    CHECK(make_name && destructor && constructor && find_method && invoke && construct && get_name && destroy);
    if (failures) return;
    drop_name = destructor(GDEXTENSION_VARIANT_TYPE_STRING_NAME);
    GDExtensionPtrConstructor copy_name = constructor(GDEXTENSION_VARIANT_TYPE_STRING_NAME, 1);
    CHECK(drop_name && copy_name);
    if (failures) return;

    // ClassDB hashes for the pinned API. Check every binding before invoking a method.
    GDExtensionMethodBindPtr notify = bind_method("Object", "notification", 4023243586);
    GDExtensionMethodBindPtr count = bind_method("Image", "get_reference_count", 3905245786);
    GDExtensionMethodBindPtr inherited = bind_method("RefCounted", "get_reference_count", 3905245786);
    GDExtensionMethodBindPtr increment = bind_method("RefCounted", "reference", 2240911060);
    GDExtensionMethodBindPtr decrement = bind_method("RefCounted", "unreference", 2240911060);
    CHECK(notify && count && inherited && increment && decrement);
    if (failures) return;
    uint64_t image_name;
    make_name(&image_name, "Image");
    void *object = construct(&image_name);
    drop_name(&image_name);
    CHECK(object != NULL);
    if (!object) return;
    int64_t postinitialize = 0;
    uint8_t reversed = 0;
    const void *args[] = { &postinitialize, &reversed };
    invoke(notify, object, args, NULL);
    guarded_call(object, count, "Image.get_reference_count", 1, 8);
    guarded_call(object, increment, "RefCounted.reference", 1, 1);
    guarded_call(object, inherited, "RefCounted.get_reference_count", 2, 8);
    guarded_call(object, decrement, "RefCounted.unreference", 0, 1);
    guarded_call(object, count, "Image.get_reference_count", 1, 8);

    const char *behavior = getenv("NAME_BEHAVIOR");
    const char *amount = getenv("NAME_CALLS");
    if (behavior && amount) {
        int n = atoi(amount);
        CHECK(n >= 0 && n <= 100000);
        CHECK(!strcmp(behavior, "adopt") || !strcmp(behavior, "copy_only") || !strcmp(behavior, "balanced_copy"));
        for (int i = 0; !failures && i < n; i++) {
            uint64_t returned;
            CHECK(get_name(object, library, &returned));
            if (failures) break;
            if (strcmp(behavior, "adopt")) {
                uint64_t copied;
                const void *copy_args[] = { &returned };
                copy_name(&copied, copy_args);
                drop_name(&copied);
            }
            // Negative control deliberately leaves the original name outstanding
            // for this single process. All runs use fresh Godot processes.
            if (strcmp(behavior, "copy_only")) drop_name(&returned);
        }
        printf("NAMES mode=%s calls=%d\n", behavior, n);
    }
    guarded_call(object, decrement, "RefCounted.unreference", 1, 1);
    destroy(object);
    printf("PROBE failures=%d\n", failures);
    fflush(stdout);
}

static void done(void *data, GDExtensionInitializationLevel level) { (void)data; (void)level; }
GDExtensionBool return_slot_probe(GDExtensionInterfaceGetProcAddress get, GDExtensionClassLibraryPtr owner, GDExtensionInitialization *init) {
    resolve = get;
    library = owner;
    *init = (GDExtensionInitialization){GDEXTENSION_INITIALIZATION_SCENE, NULL, test, done};
    return 1;
}
