cmake_minimum_required(VERSION 3.16)
project(s600_gimbal_interfaces)
find_package(ament_cmake REQUIRED)
# The Jazzy board image ships the generators individually.
find_package(rosidl_cmake REQUIRED)
find_package(rosidl_generator_c REQUIRED)
find_package(rosidl_generator_cpp REQUIRED)
find_package(rosidl_typesupport_fastrtps_cpp REQUIRED)
find_package(rosidl_typesupport_introspection_cpp REQUIRED)
find_package(rosidl_generator_py REQUIRED)
find_package(rosidl_typesupport_fastrtps_c REQUIRED)
find_package(rosidl_typesupport_introspection_c REQUIRED)
rosidl_generate_interfaces(${PROJECT_NAME}
  "srv/GetState.srv"
  "srv/SetPosition.srv")
ament_export_dependencies(rosidl_default_runtime)
ament_package()
