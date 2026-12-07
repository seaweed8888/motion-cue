#include "motioncue.h"
// Portable processing entry point, shared by the board loop and native checks.
namespace motioncue {
int process_sample(Segmenter& segmenter, Session& session, const Sample& sample) {
    if(!segmenter.push(sample))return -1;
    int label=classify(features(segmenter.event));
    if(!session.live)return -1;
    session.mode.gesture(label);
    return label;
}
}
