// A practice board: the real Noob VM and command dispatcher from esp/common, without hardware, speaking NRP/1 on stdin/stdout.
#include <poll.h>
#include <unistd.h>
#include <chrono>
#include <iostream>
#include "commands/noob_command_dispatcher.h"
#include "core/noob_capability_registry.h"
#include "protocol/noob_protocol.h"
#include "vm/noob_vm.h"

int main() {
  NativeRegistry natives;
  CapabilityRegistry capabilities;
  NoobVm vm(natives);
  CommandDispatcher dispatcher("PracticeBoard", "sim", vm, natives, capabilities);
  const auto start = std::chrono::steady_clock::now();
  std::string input;
  while (true) {
    noob_test_millis = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - start).count();
    vm.tick(20000);
    pollfd in{0, POLLIN, 0};
    if (poll(&in, 1, vm.state() == VmState::RUNNING ? 0 : 5) <= 0) continue;
    char data[4096];
    const ssize_t count = read(0, data, sizeof(data));
    if (count <= 0) return 0;
    input.append(data, count);
    for (size_t end; (end = input.find('\n')) != std::string::npos; input.erase(0, end + 1)) {
      NoobRequest request;
      String error;
      const bool good = NoobProtocol::parse(String(input.substr(0, end)), request, error);
      std::cout << (good ? dispatcher.dispatch(request) : NoobProtocol::fail("-", "BAD_FRAME", error)).c_str() << std::endl;
    }
  }
}
