get_filename_component(_perfetto_multiarch_dir "${CMAKE_CURRENT_LIST_DIR}/../.." ABSOLUTE)
get_filename_component(_perfetto_prefix "${_perfetto_multiarch_dir}/../.." ABSOLUTE)

find_package(Threads REQUIRED)

add_library(perfetto::client STATIC IMPORTED)
set_target_properties(perfetto::client PROPERTIES
  IMPORTED_LOCATION "${_perfetto_multiarch_dir}/libperfetto_sdk.a"
  INTERFACE_INCLUDE_DIRECTORIES "${_perfetto_prefix}/include/perfetto"
  INTERFACE_COMPILE_OPTIONS "$<$<COMPILE_LANGUAGE:CXX>:-fno-rtti>"
  INTERFACE_LINK_LIBRARIES "z;Threads::Threads"
)
