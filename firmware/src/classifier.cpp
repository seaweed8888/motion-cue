#include "motioncue.h"
#include "gesture_model.h"
#include <algorithm>
#ifndef MOTIONCUE_CLASS_COUNT
#define MOTIONCUE_CLASS_COUNT 4
#endif
namespace motioncue {
const bool model_ready = MOTIONCUE_MODEL_READY;
int classify(const Features& values) {
#if MOTIONCUE_MODEL_READY
    float probabilities[MOTIONCUE_CLASS_COUNT]{};
    auto input=values;
    if(gesture_model_predict_proba(input.data(),input.size(),probabilities,MOTIONCUE_CLASS_COUNT)<0)return 0;
    int label=std::max_element(probabilities,probabilities+MOTIONCUE_CLASS_COUNT)-probabilities;
    return probabilities[label]>=MOTIONCUE_THRESHOLD?label:0;
#else
    (void)values;
    return 0;
#endif
}
}
