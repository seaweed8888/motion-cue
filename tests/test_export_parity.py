import numpy as np
import pytest
import pickle
from pathlib import Path
from sklearn.ensemble import RandomForestClassifier
from training.export_model import export
from .cpp import compile_cpp, run


def test_final_firmware_model_matches_artifact(tmp_path):
    artifact = pickle.loads(Path("models/FINAL/best.pkl").read_bytes())
    export(artifact, tmp_path / "gesture_model.h")
    assert (tmp_path / "gesture_model.h").read_bytes() == Path(
        "firmware/include/gesture_model.h").read_bytes()
    model = artifact["model"]
    rng = np.random.default_rng(250)
    samples = rng.normal(size=(256, 55)).astype(np.float32)
    for feature in range(55):
        thresholds = [threshold for tree in model.estimators_
                      for index, threshold in zip(tree.tree_.feature, tree.tree_.threshold)
                      if index == feature]
        if thresholds:
            samples[:, feature] = rng.uniform(min(thresholds)-1, max(thresholds)+1, 256)
    executable = compile_cpp(tmp_path, '''
#include "gesture_model.h"
#include <iostream>
#include <iomanip>
int main(){float x[55],p[MOTIONCUE_CLASS_COUNT];while(std::cin>>x[0]){
for(int i=1;i<55;++i)std::cin>>x[i];
gesture_model_predict_proba(x,55,p,MOTIONCUE_CLASS_COUNT);
for(float v:p)std::cout<<std::setprecision(9)<<v<<" ";std::cout<<"\\n";}}
''', includes=[tmp_path])
    actual = np.fromstring(run(executable, samples), sep=" ").reshape(-1, 5)
    np.testing.assert_allclose(actual, model.predict_proba(samples), atol=.012, rtol=0)


@pytest.mark.parametrize("class_count", [4, 5])
def test_export_scores_and_labels(tmp_path, class_count):
    rng = np.random.default_rng(250)
    x = rng.normal(size=(200,55)).astype(np.float32)
    y = np.arange(200)%class_count
    model = RandomForestClassifier(n_estimators=20,max_depth=5,random_state=250).fit(x,y)
    export(dict(model=model, feature_version=1, threshold=.75, synthetic=True), tmp_path/"gesture_model.h")
    executable = compile_cpp(tmp_path, '''
#include "gesture_model.h"
#include <iostream>
#include <iomanip>
int main(){float x[55],p[MOTIONCUE_CLASS_COUNT];while(std::cin>>x[0]){
for(int i=1;i<55;++i)std::cin>>x[i];gesture_model_predict_proba(x,55,p,MOTIONCUE_CLASS_COUNT);
for(float v:p)std::cout<<std::setprecision(9)<<v<<" ";std::cout<<"\\n";}}
''', includes=[tmp_path])
    held_out = rng.normal(size=(50,55)).astype(np.float32)
    actual = np.fromstring(run(executable, held_out),sep=" ").reshape(-1,class_count)
    expected = model.predict_proba(held_out)
    np.testing.assert_allclose(actual, expected, atol=.012,rtol=0)
    # Quantized leaves can move near-ties; require agreement on clear winners.
    sorted_scores = np.sort(expected,axis=1)
    clear = sorted_scores[:,-1]-sorted_scores[:,-2] > .024
    np.testing.assert_array_equal(actual[clear].argmax(axis=1),expected[clear].argmax(axis=1))


@pytest.mark.parametrize("class_count", [4, 5])
def test_firmware_classifier_uses_exported_model(tmp_path, class_count):
    labels = np.arange(class_count)
    features = np.repeat(labels[:, None], 55, axis=1).astype(np.float32)
    model = RandomForestClassifier(n_estimators=2, bootstrap=False, random_state=1).fit(features, labels)
    assert np.all(model.predict_proba(features).max(axis=1) > .75)
    export(dict(model=model, feature_version=1, threshold=.75, synthetic=True), tmp_path / "gesture_model.h")
    executable = compile_cpp(tmp_path, '''
#include "motioncue.h"
#include <iostream>
int main(){motioncue::Features x;while(std::cin>>x[0]){
for(size_t i=1;i<x.size();++i)std::cin>>x[i];
std::cout<<motioncue::classify(x)<<"\\n";}}
''', files=["firmware/src/classifier.cpp"], includes=[tmp_path])
    np.testing.assert_array_equal(np.fromstring(run(executable, features), sep=" "), labels)


@pytest.mark.parametrize("threshold", [0, 1])
def test_integer_threshold_compiles(tmp_path, threshold):
    model = RandomForestClassifier(n_estimators=1, max_depth=1, random_state=1).fit(
        np.zeros((4, 55)), [0, 1, 2, 3])
    export(dict(model=model, feature_version=1, threshold=threshold, synthetic=True),
           tmp_path/"gesture_model.h")
    executable = compile_cpp(tmp_path, '''
#include "gesture_model.h"
#include <iostream>
int main(){std::cout<<MOTIONCUE_THRESHOLD;}
''')
    assert float(run(executable, [])) == threshold
