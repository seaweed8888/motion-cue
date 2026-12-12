import json
from pathlib import Path
import numpy as np
import pytest
from training.features import extract
from training.preprocess import segment
from training.train import split_events
from .cpp import compile_cpp, run


def test_segmentation_and_mode(tmp_path):
    samples = json.loads(Path("data/sample/continuous.json").read_text())["samples"]
    expected = list(segment(samples))
    assert len(expected)==1
    executable=compile_cpp(tmp_path, '''
#include "motioncue.h"
#include <cassert>
#include <iostream>
int main(){motioncue::ControlMode m;m.gesture(1);assert(!m.armed);m.gesture(3);
assert(m.armed);m.gesture(1);assert(m.armed);m.gesture(3);assert(!m.armed);
motioncue::Session connection;connection.pulse("one","a",0);connection.mode.armed=true;
connection.tick(1201);assert(!connection.mode.armed);assert(!connection.live);
connection.pulse("two","b",1300,"stale-arm",true);assert(!connection.mode.armed);
int label=motioncue::classify(motioncue::Features{});assert(label>=0 && label<=4);
motioncue::Segmenter s;motioncue::Sample r;int count=0;
while(std::cin>>r.t){for(float& x:r.axis)std::cin>>x;if(s.push(r))++count;}
std::cout<<count;}
''', ["firmware/src/segmenter.cpp","firmware/src/control_mode.cpp","firmware/src/session.cpp",
      "firmware/src/main.cpp","firmware/src/features.cpp","firmware/src/classifier.cpp"])
    assert int(run(executable,samples))==len(expected)
    still=np.zeros((400,7),dtype=np.float32);still[:,0]=np.arange(400)/100;still[:,3]=9.81
    assert list(segment(still))==[]
    assert int(run(executable,still))==0
    still[:,4]=2
    assert list(segment(still))==[]
    assert int(run(executable,still))==0


def test_invalid_features_and_split_leakage():
    with pytest.raises(ValueError):extract([[0]*7]*3)
    with pytest.raises(ValueError):split_events([],{"train":["a"],"validation":["a"],"test":["b"]})


@pytest.mark.parametrize("rate", [100, 500])
def test_segment_windows_match_firmware(tmp_path, rate):
    samples = np.zeros((3 * rate, 7), dtype=np.float32)
    samples[:, 0] = np.arange(len(samples)) / rate
    samples[:, 3] = 9.81
    samples[rate//2:3*rate//5, 4] = 2
    samples[3*rate//2:8*rate//5, 4] = 1
    expected = list(segment(samples))
    assert len(expected) == 2
    executable = compile_cpp(tmp_path, '''
#include "motioncue.h"
#include <iostream>
#include <iomanip>
int main(){motioncue::Segmenter s;motioncue::Sample r;
while(std::cin>>r.t){for(float& x:r.axis)std::cin>>x;
if(s.push(r)){for(const auto& sample:s.event){
std::cout<<std::setprecision(9)<<sample.t;
for(float x:sample.axis)std::cout<<" "<<x;
std::cout<<"\\n";}}}}
''', ["firmware/src/segmenter.cpp"])
    actual = np.fromstring(run(executable, samples), sep=" ").reshape(-1, 7)
    np.testing.assert_allclose(actual, np.concatenate(expected), rtol=1e-7, atol=1e-7)


@pytest.mark.parametrize("rate", [100, 500])
def test_firmware_drops_gapped_gesture_and_recovers(tmp_path, rate):
    samples = np.zeros((3 * rate, 7), dtype=np.float32)
    samples[:, 0] = np.arange(len(samples)) / rate
    samples[:, 3] = 9.81
    samples[rate//10:rate//5, 4] = 2
    samples[rate:11*rate//10, 4] = 2
    samples[2*rate:21*rate//10, 4] = 2
    # Two interrupted gestures also check that resetting preserves the sample rate.
    missing = np.r_[np.arange(rate//5 + 2, rate//5 + 5),
                    np.arange(11*rate//10 + 2, 11*rate//10 + 5)]
    samples = np.delete(samples, missing, axis=0)
    executable = compile_cpp(tmp_path, '''
#include "motioncue.h"
#include <cassert>
#include <iostream>
#include <limits>
#include <stdexcept>
int main(){
for(float rate : {0.f, -1.f, 1001.f, std::numeric_limits<float>::infinity(),
                  std::numeric_limits<float>::quiet_NaN()}){
bool rejected=false;
try{motioncue::Segmenter invalid(rate);}catch(const std::invalid_argument&){rejected=true;}
assert(rejected);}
motioncue::Segmenter s(RATE);motioncue::Sample r;int count=0;
while(std::cin>>r.t){for(float& x:r.axis)std::cin>>x;if(s.push(r)){
assert(s.event.front().t>1.5f);++count;}}
std::cout<<count;}
'''.replace("RATE", str(rate)), ["firmware/src/segmenter.cpp"])
    assert int(run(executable, samples)) == 1
