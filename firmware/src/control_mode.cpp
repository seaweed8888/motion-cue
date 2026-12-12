#include "motioncue.h"
namespace motioncue {
void ControlMode::gesture(int label) {
    if (label == 3) armed = !armed;
}
}
