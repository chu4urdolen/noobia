# Nexus detect test fixtures

These JPEGs exercise real object detection offline. Each is a 960-pixel Wikimedia Commons thumbnail of a file explicitly dedicated to the public domain under CC0 1.0. The person is an unidentifiable silhouette. The test only depends on the class present in each image.

| Fixture | Commons file page | Author | License | SHA-256 of this thumbnail |
| --- | --- | --- | --- | --- |
| `cat.jpg` | https://commons.wikimedia.org/wiki/File:Cat_on_home.jpg | FahimHP | CC0 1.0 | `6a9993f1e3eeed66a482c62d3cda9b1c64120dc0e5f6d579101f4ad92a864cc4` |
| `dog.jpg` | https://commons.wikimedia.org/wiki/File:Dog_(41625601132).jpg | Jusotil_1943 | CC0 1.0 | `68c55d77de905ea4bfacd733874269ac19c03f68e8cd25158d1f41a6dd3e15dd` |
| `person.jpg` | https://commons.wikimedia.org/wiki/File:Walking_Silhouette_(Unsplash).jpg | Unsplash contributor (see source page) | CC0 1.0 | `dee52f8ea9e21dcc414ee9029f8306c1236daa96c93c935efbd66c002ddac880` |

Downloaded on 2026-12-20 through each Commons `Special:Redirect/file` thumbnail link. Commons records the original file's license and provenance on the linked pages. Do not silently substitute a new image: rerun the model detection test and update the provenance and hash.
