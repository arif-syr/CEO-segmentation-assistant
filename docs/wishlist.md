## **Segmentation Assistant**

### What it is & problem it solves

A critical component of collecting data in CEO is interpreting satellite imagery to identify and extract information about relevant features on a variety of landscapes. However, determining boundaries via satellite imagery is challenging, especially in circumstances where data is scarce.

The Segmentation Assistant automates the primarily manual, time-consuming, task of interpreting satellite imagery to identify boundary types on the landscape. Utilizing the Segment Anything Model (SAM) ([Kirillov et al., 2023](https://arxiv.org/abs/2304.02643)) *There is a later version of this - SAM-3*, the Segmentation Assistant creates interactive prompts to highlight key features within a geographic boundary, geared toward agricultural field boundaries. 

**Proof of concept:** Group adjacent pixels with similar spectral characteristics into segments, and allow interpreters to answer questions on those groupings. 

**Advancements:**

* Allow users to select points on a map and input the type for those points (e.g., field, forest, etc). The entire area is segmented based on the input  
* As the model is trained, the user can also receive suggestions of segmented areas based on type (field, forest, etc) within the map, and save those to the project. 

### Why it matters

**For users:** Collecting data on features is currently tedious. Editing suggested features is much faster and may help data collection onboarding.

* User Story:  
  * As a Senior Scientist working in agricultural field research, I would like to automate extraction of field-level data, such as crop boundaries or vegetation patterns, to enable faster and more consistent analyses. 

**Strategically:** Multiple high priority stakeholders, and frequent CEO users desire this feature and consider it important for their work 
