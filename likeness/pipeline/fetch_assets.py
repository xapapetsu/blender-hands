"""Download the open assets the pipeline needs into likeness/assets/:
 - MakeHuman hm08 base mesh (CC0 1.0)            base.obj
 - MediaPipe Face Landmarker model (Apache 2.0)  face_landmarker.task"""
import os
import urllib.request

A = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")
os.makedirs(A, exist_ok=True)
FILES = {
    "base.obj": "https://raw.githubusercontent.com/makehumancommunity/makehuman/master/makehuman/data/3dobjs/base.obj",
    "face_landmarker.task": "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task",
}
for name, url in FILES.items():
    dst = os.path.join(A, name)
    if not os.path.exists(dst):
        print("downloading", name)
        urllib.request.urlretrieve(url, dst)
print("assets ready in", os.path.abspath(A))
