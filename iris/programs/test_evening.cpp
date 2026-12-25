// Run Iris's own colours through the firmware interpreter with a virtual clock.
#include "vm/noob_vm.h"
#include <cassert>
#include <cstdio>
#include <string>
#include <vector>

static unsigned step;
static NativeResult led(const int32_t *args, uint8_t count) {
  const int expected[][3] = {{32,12,2}, {2,8,32}, {0,0,2}, {32,12,2}, {2,8,32}, {0,0,2}, {0,0,0}};
  const unsigned times[] = {0,2000,4000,5500,7500,9500,11000};
  assert(count == 3 && step < 7 && noob_test_millis == times[step]);
  for (int i=0; i<3; ++i) assert(args[i] == expected[step][i]);
  printf("%lu ms RGB %d %d %d\n", (unsigned long)noob_test_millis,args[0],args[1],args[2]);
  ++step;
  return {true, 0, ""};
}

int main(int argc, char **argv) {
  assert(argc == 2);
  std::string hex = argv[1];
  std::vector<uint8_t> bytes;
  for (size_t i=0; i<hex.size(); i+=2)
    bytes.push_back(uint8_t(std::stoul(hex.substr(i,2),nullptr,16)));
  NativeRegistry registry;
  assert(registry.add(130, "LED_RGB", led));
  NoobVm vm(registry);
  String error;
  assert(vm.load(bytes.data(), bytes.size(), error) && vm.run(error));
  for (noob_test_millis=0; noob_test_millis<=11000; ++noob_test_millis) vm.tick(128);
  assert(step==7 && vm.state()==VmState::HALTED);
  puts("HALTED");
}
